# PaaS on vdc-cluster

Deploy a public Docker image with one command and get a campus URL. Each app gets its own
nginx router and replicas, rolling updates, scaling by request rate and a managed PostgreSQL.
The PaaS is a customer of the layer below: it only calls the **cloud API** and the
**container service API**, with a tenant token. It never calls `hubctl` or `docker` on a host.

```
paas CLI ──▶ <lab-pc>:<paas port> ──▶ VM paas-cp (tenant-paas): control plane (Python, Flask)
                                          │ API + reconciler + autoscaler, with your tenant token
                                          ├──▶ container service API: containers on container hosts
                                          └──▶ cloud API: campus ports

campus user ──▶ <lab-pc>:<app port> ──▶ <app>-rt… router (nginx) ──▶ <app>-… replicas
                                                                └──▶ <db>-pg… postgres (managed DB)
```

| Piece | Where | Made by |
|---|---|---|
| Control plane (`api/controlplane`) | VM `paas-cp`, built by `iac/` | vdc.py + Ansible |
| Router per app (`nginx:alpine`) | a container host | the control plane, via the container service |
| Replicas, databases | container hosts (`ctr-tenant-p-N`) | the control plane, via the container service |
| Campus URL per app | a campus port on `<lab-pc>` | the control plane, via the cloud API |
| Backup workers (`backup/`) | VMs `paas-backup-1`, `paas-backup-2`, on different nodes | Ansible, via the cloud API |

## Quick start (D3: deploy a sample app from campus)

```bash
pip install ./paas/cli                     # Python 3.9+; installs the `paas` command
paas login --url http://<lab-pc>:<paas port>   # your tenant user and password (same as the portal)
paas deploy hello traefik/whoami --replicas 2
#   ... hello: changed - release 1, 2 replica(s), http://<lab-pc>:47011
curl http://<lab-pc>:47011/                # from any campus PC; refresh: the Hostname changes
paas list
paas delete hello
```

Ask the team for the PaaS URL (`<lab-pc>:<paas port>`); `ansible-playbook iac/smoke.yml` prints it.

## Commands

| Command | What it does |
|---|---|
| `paas login [--url URL] [-u USER]` | log in with a tenant user of the cloud (no separate PaaS account) |
| `paas deploy APP IMAGE [--port 80] [--replicas N] [--env K=V]... [--memory 256] [--cpus 0.5] [--health-path /] [--campus-port 47002]` | create the app, or roll out what changed; **does nothing if it already matches**. `--campus-port` pins the URL's port (the cloud API's tenant-port range); it stays with the app, also through failover, and an app that already has another port is not moved |
| `paas scale APP N` | N replicas (1-20) |
| `paas logs APP [--tail 100] [--router]` | output of every replica, merged by time |
| `paas env APP` / `paas env APP KEY=VALUE... [--unset KEY]` | show / change env vars (a rolling update) |
| `paas delete APP [--yes]` | the app, its replicas, router and campus port |
| `paas list` | my apps and databases, their status and URL |
| `paas info APP [--json]` | URL, image, release, and every replica with its **container host** |
| `paas rollback APP` | deploy the previous image again |
| `paas autoscale APP --min 1 --max 5 --rps 20` / `--off` | scale by request rate |
| `paas metrics APP` | CSV: time, requests per second, replicas, container hosts |
| `paas hosts` | the container hosts and what runs on each |
| `paas events [--project P]` | what the PaaS did: scaling, failover, rollouts |
| `paas db create NAME [--version 16]`, `db info NAME`, `db delete NAME`, `db attach NAME APP` | managed PostgreSQL |

Every change prints its progress and exits with 1 when it fails, so scripts and pipelines can
rely on it. In a pipeline, `PAAS_URL`, `VDC_USER` and `VDC_PASS` in the environment log in
without asking. Every command can be run twice: the second run prints `unchanged`.

**Images:** public images only (Docker Hub, public GHCR packages). The container hosts pull
without credentials.

**Rolling update:** `deploy` with a new image (or `env`, `rollback`, `db attach`) starts one new
replica, waits until it answers HTTP on the health path, adds it to the router, takes one old
replica out of the router and removes it, then the next. If a new replica never answers, it is
removed and the old ones keep serving; the command fails. Tested with a request every 0.2 s
during two rolling updates: no failed request.

## Managed PostgreSQL

```bash
paas db create shopdb                 # postgres:16-alpine, user app, a generated password
paas db attach shopdb shop            # sets DATABASE_URL on the app (rolling update)
paas db info shopdb                   # host, port, user, password, URL, newest dump
```

The database is reachable from the apps (on the tenant network), not from campus.

**Backups.** The container service has no volumes, so a database's data lives only in its
container. Two backup workers, small VMs of their own (`backup/paas_backup.py`), dump every PaaS
database with `pg_dump` each minute to their own disk and keep the last 30 dumps of each. If a
database's container host is lost (or its container fails), the PaaS starts it again elsewhere,
**loads its newest dump** (from whichever worker has the newest one), and only then gives the
attached apps the new `DATABASE_URL`. `paas events` says which dump came back. At most about a
minute of writes is lost: the ones after the last dump.

## Autoscaling and the load test

```bash
paas autoscale hello --min 1 --max 5 --rps 20     # 20 requests/s per replica
./loadtest.sh hello http://<lab-pc>:<app port>/ 240 10 360    # ab for 240 s, then 6 min to scale down
#   saves loadtest-hello-<time>.csv (paas metrics) and ...-events.txt (paas events)
python3 plot_scaling.py loadtest-hello-<time>.csv scaling.png --app hello --load-start HH:MM:SS --load-end HH:MM:SS
```

Measured (`evidence/paas/d4-scaling-graph.png`): 50-62 req/s took `hello` from 1 to 3 to 4
replicas and from 2 to 3 container hosts; after the load it went back to 1 replica and 2 hosts
(one of them the spare). With `traefik/whoami`, ab reports many "Failed requests": they are
all `Length` failures (each replica answers a slightly different body), not errors.

Every 10 s the router writes `PAAS_REQUESTS <total>` to its log. The autoscaler reads it,
averages the rate over 30 s and wants `ceil(rate / rps)` replicas within min-max. It scales up
at once and down one replica at a time after the rate has been low for 60 s
(`scaleDownDelaySeconds`). Container hosts follow through the container service: a replica
that fits on no host makes it create one; the reconciler keeps exactly one spare empty host and
removes other hosts that stay empty for 2 minutes (`hostIdleSeconds`). That is the scale-down
procedure for container hosts.

## How it works

**No database of its own.** The control plane keeps no state. Everything it needs is in the
container service (each container's env: `PAAS_APP`, `PAAS_ROLE` replica/router/database,
`PAAS_RELEASE`, `PAAS_CAMPUS_PORT`, ...) and in the cloud API (campus ports). Rebuilding or
restarting the control plane loses nothing. Env vars starting with `PAAS_` are reserved.

**Your token, your tenant.** The CLI logs in with a cloud tenant user; the control plane checks
the token (`GET /auth/me`) and calls the container service with it, so containers land in that
user's tenant, under its quota and its bill. For now everything runs in `tenant-paas`.

**The router** is a stock `nginx:alpine` container. Its start command installs a small script,
`paas-sync`, that fetches the router's config from the control plane
(`/internal/routers/<name>/config`), checks it with `nginx -t` and reloads. The control plane
runs `paas-sync` through the container service's exec API whenever replicas change, and the
router also re-syncs every 30 s on its own. (The deployed `vdc-host` only runs one-word exec
commands, hence the script.) nginx retries another replica when one fails, so a dead replica
costs no requests.

**The URL stays the same.** The campus port is opened by the control plane (cloud API), not by
the container service, so when the router has to move, the same port number is pointed at the
new router.

**The reconciler** (every 20 s, `reconciler.py`), with the PaaS's own login (the `agentAccounts`
in its config, by default the tenant user that ran the IaC):
- replaces a replica, router or database whose container stopped or failed;
- when **every container of a host stopped answering for 3 passes** (about a minute), removes
  them, takes the host out of service and starts all of it again on other hosts: router on the
  same campus port, replicas, database (then the new `DATABASE_URL`). An **empty** host has no
  container to ask, so for it the control plane tries its SSH port; a dead empty host must go
  too, or the container service keeps placing new containers on it (it is the emptiest);
- starts a lost database with its newest dump from the backup workers (`backups.py`), before
  the apps get its new `DATABASE_URL`;
- **tries a failed restore again on every pass** (`restores.py`). An app's settings live only on
  its containers, so if a lost host took all of them and the first restore failed too (for
  instance onto a second host of the same laptop, not known to be dead yet), the plan (release,
  env, campus port, autoscaling; or a database's version and password) is kept in
  `/var/lib/paas/pending-restores.json` until a later pass succeeds, on the same URL. `paas list`
  shows such an app as `waiting to start again`; `paas deploy` or `paas delete` of that name
  (and `paas db create` / `db delete`) cancels the plan;
- points a campus port at its router again if it drifted;
- replaces a router that still asks an old `paas-cp` address for its replica list (after `paas-cp`
  was rebuilt on another laptop, its address is new), on the same campus port;
- keeps one spare container host and removes idle ones.

Measured with a container host stopped (its VM powered off: router + database on it): host
declared lost after about 60 s, router back on the same URL about 80 s after the host died,
database back and apps re-pointed about 30 s later.

## Building the PaaS (IaC)

One command from an empty tenant; a second run changes nothing:

```bash
cd paas/iac
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && ansible-galaxy collection install -r requirements.yml
export VDC_API=http://<lab-pc>:36100 VDC_USER=<tenant user> VDC_PASS='...'
./build.sh            # lost-vms.yml, vdc.py apply -f tenant.yaml, ansible-playbook site.yml, smoke.yml
```

| File | Says |
|---|---|
| `lost-vms.yml` | (Ansible, runs first) a PaaS VM whose laptop is gone (the hub says its state is `unknown` for a minute) is deleted and its address held, so the next two steps make it again; `vdc.py` alone would stop with "hvNNN is unreachable". A VM that is only stopped is left to them |
| `tenant.yaml` | (vdc.py) the SSH key and the VM `paas-cp` (small, alpine) |
| `site.yml` | (Ansible) the API's campus port; on `paas-cp`: Python, a venv, the code, `/etc/paas/config.json`, the OpenRC service `paas-api`, `psql` and an SSH key for the workers; the backup workers' VMs (in the placement group `paas-backup`, which `vdc.py` cannot ask for) with `pg_dump`, `/etc/paas-backup/config.json` and the OpenRC service `paas-backup` |
| `smoke.yml` | the API answers on its campus port; prints `PAAS_URL=...` |
| `vars.yml` | settings: VM name, API port, tuning of the loops |
| `build.sh` | the one command: the four above in order |
| `ci-setup.sh` | the first step of every pipeline job |
| `ansible.cfg`, `inventory.ini` | the starting inventory is `localhost` only; `site.yml` adds the VM itself. Keep `inventory` pointing at a file: pointed at this folder, Ansible would run `build.sh` as an inventory script, which runs Ansible again, without end |

Tested from a completely empty tenant (no VMs, ports or keys): `./build.sh` built the PaaS in
81 s; then `vdc.py plan` showed no changes and a second run, `--check` and `./build.sh` again
all reported `changed=0`. A new VM is still booting when `vdc.py` returns; `site.yml` waits for
its SSH (up to 5 minutes), and keeps one known-hosts file per VM incarnation, so a rebuilt VM
(new host key, same SSH port) is accepted while an existing one is still checked.

Idempotence check (what the pipeline does): `python3 vdc.py plan -f tenant.yaml` prints
`no changes`, and a second `ansible-playbook site.yml` reports `changed=0`.
`ansible-playbook site.yml --check --diff` shows what a run would change without touching
anything. The SSH key Ansible uses is `iac/.secrets/id_paas` (made by `build.sh`, not in git).

Optional environment: `PAAS_API_CAMPUS_PORT` (keep the PaaS URL on a fixed port),
`PAAS_AGENT_USER`/`PAAS_AGENT_PASS` (a separate login for the loops),
`PAAS_CONTAINER_SERVICE` (default `http://<lab-pc>:8080/addon/containers`, the portal's
pass-through, which the tenant network reaches).

## Infrastructure pipeline

`.github/workflows/paas-infra.yml` (GitHub reads workflows only from the repository root):

| When | What |
|---|---|
| pull request touching `paas/` | `vdc.py plan` and `site.yml --check --diff`, in the job summary |
| push to `main` | `vdc.py apply`, `site.yml`, idempotence check (fails on any change), `smoke.yml` |

Setup: a self-hosted runner with the label `vdc` on a campus PC outside the cluster (as in
iac-lab example 4), with `python3`. Repository secrets: `VDC_USER`, `VDC_PASS` (a tenant user
for the pipeline), `PAAS_SSH_KEY` (the content of `iac/.secrets/id_paas`); variable `VDC_API`.

**From the SaaS pipeline** (application pipeline), install the CLI and deploy:

```yaml
      - run: pip install ./paas/cli        # or from this repository
      - env: {PAAS_URL: "${{ vars.PAAS_URL }}", VDC_USER: "${{ secrets.VDC_USER }}", VDC_PASS: "${{ secrets.VDC_PASS }}"}
        run: |
          PREVIOUS=$(paas info saas --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["image"])') || true
          paas deploy saas-staging ghcr.io/<org>/saas:${GITHUB_SHA} --port 8080 --health-path /health
          curl -fsS "$(paas info saas-staging --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["url"])')/health"
          paas deploy saas ghcr.io/<org>/saas:${GITHUB_SHA} --port 8080 --health-path /health
```
and, if the production smoke test fails, `paas deploy saas "$PREVIOUS"` (or `paas rollback saas`).

## Metering

Two command metrics for `vdc_meter.py` (`metering/metrics-paas.json` has the entries to add to
its `metrics.json`); both use only the container service API and the standard library:

| Script | Prints | Kind |
|---|---|---|
| `metering/paas_app_hours.py` | `TENANT app:<project> <running containers>` (replicas + router, or the database) | gauge per hour: container-hours per app |
| `metering/paas_requests.py` | `TENANT app:<project> <requests since the last round>` from the routers' `PAAS_REQUESTS` lines | amount |

Summed over a tenant's projects, the container-hours equal the tenant's container-hours from
the `count` metric of vdc-containers, which run on the container hosts billed as VM-hours: the
three levels add up.

## Runbook

| Situation | What happens / what to do |
|---|---|
| A laptop with a container host is pulled | Nothing to do. Apps keep answering from replicas on other hosts (nginx skips dead ones). After about a minute the reconciler moves everything off the host (`paas events` shows each step); an app whose router was there is back on the same URL in about 80 s. |
| The laptop comes back | The PaaS deleted the lost host's VM, but a laptop that only lost its cable still runs that VM, with its old address and old containers (the old database still has its data). The PaaS held that address (an extra address, `paas events` names it) so no new VM gets it and nothing clashes. Before plugging the laptop in, restart its spokes (a restarted spoke only starts the VMs the hub still lists), then release the address: portal → External access → Extra addresses, or `DELETE /tenant/ips/<address>`. If `paas hosts` still lists the host (status `deleting`), delete it again with `DELETE /addon/containers/hosts/<name>`. |
| The laptop with `paas-cp` is pulled | Apps keep serving; deploys, autoscaling and failover pause. Run the infrastructure pipeline (Actions > paas-infra > Run workflow) or `./build.sh`: `lost-vms.yml` sees that `paas-cp`'s node does not answer, deletes the VM and holds its address, and the rest of the run makes a new `paas-cp` on a laptop that is there (a backup worker on the same laptop too). Nothing is lost: the control plane keeps no state, and the API keeps its campus port number if `PAAS_API_CAMPUS_PORT` is set. **Before that laptop joins again, restart its spokes**: otherwise the old `paas-cp` starts too, and two control planes act on the tenant. Then release the held address (as for a container host). |
| A backup worker is stopped, gone or in error | Databases and apps keep running; the other worker keeps dumping. Run the IaC again (`./build.sh` or the infra pipeline): it creates a missing worker and starts a stopped one, like `vdc.py` does for `paas-cp`. A worker in error makes the run stop with a message: delete that VM (portal, or `DELETE /tenant/vms/<name>`), then run again. A worker with no database to dump says so once in `/var/log/paas-backup/worker.log`. |
| A deploy fails | `paas logs APP`, `paas info APP`; the old replicas kept serving. Fix the image or `--port` / `--health-path`, deploy again. |
| `paas` says the PaaS does not answer | `ansible-playbook iac/smoke.yml`; on the VM: `doas rc-service paas-api status`, `/var/log/paas/api.log`. |

## Known limits

- **Replicas are not forced apart.** The container service puts a container on the fullest host
  that fits (about 3 replicas of 256 MB per host), so the replicas of a small app often share a
  host; they spread once a host is full. `paas info` shows which host each replica is on. The
  hosts themselves are kept on different laptops by the cluster's `spread` placement policy.
- **A lost database loses its last minute of writes**: it comes back with its newest dump, and
  the workers dump once a minute. A database younger than 2 minutes has no dump yet (the
  workers leave a new database alone that long, so that the control plane can fill one that
  starts again before an empty dump gets taken). If both workers and the database are lost at
  once, the database starts empty.
- **The two workers are on different nodes, not always different laptops** (a laptop can run
  several spokes). `./cluster.sh hubctl vm placement paas-backup-1` on the hub shows where.
- **`pg_dump` 17 dumps PostgreSQL up to 17.** A database created with a newer `--version` gets
  no dumps until `backup_pg_version` in `iac/vars.yml` is raised too.
- Dumps of a deleted database stay on the workers (its last 30), in
  `/var/lib/paas-backup/<tenant>/<database>/`.
- **Each lost host holds one extra address** until someone releases it, and a tenant may hold
  only `max_ips` of them (2 by default; the provider raises it with
  `PUT /provider/tenants/<tenant>/quota`). When none is left, failover still works, but the event
  says the address could not be held.
- **Public images only** (the container service has no registry login).
- Apps of one tenant share its network: an app can reach another app's replica ports; the
  database password is what protects a database.
- Background loops (failover, autoscaling) run for the tenants in `agentAccounts`; apps of
  other tenants get every command but not those loops.

## Files

| Path | |
|---|---|
| `api/controlplane/` | the control plane: `web.py` (HTTP API), `apps.py` (deploy, scale, env, rollout), `databases.py`, `backups.py` (restore from the workers), `restores.py` (failed restores, tried again), `router.py` (nginx config, router container, request counter), `reconciler.py` (failover, drift, hosts), `autoscaler.py`, `state.py` (reads what exists), `containers.py` / `cloud.py` (the two APIs), `sessions.py`, `operations.py` |
| `cli/paas.py` | the CLI (`pip install ./cli`) |
| `backup/paas_backup.py` | the backup worker: dumps every database each minute; answers the control plane's `newest` and `send` over SSH (its key may run nothing else) |
| `iac/` | `tenant.yaml`, `site.yml`, `smoke.yml`, `build.sh`, `ci-setup.sh`; `vdc.py`, `vdc_api.py` from iac-lab |
| `metering/` | the two `vdc_meter.py` command metrics and their `metrics.json` entries |
| `loadtest.sh`, `plot_scaling.py` | the D4 load test and its graph (`plot_scaling.py` needs matplotlib) |
| `../.github/workflows/paas-infra.yml` | the infrastructure pipeline |

## Version 2
