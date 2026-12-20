# Evidence for the Final Report Draft (Group 2)

Screenshots picked from the Phase 1–7 tabs of the team doc.
Unzip in the root of the repo, so the files land in evidence/ (the report cites these paths).
Real campus/VPN IPs and hub/spoke underlay addresses are covered with <lab-pc>, <hub>, <spoke>.
Tenant overlay addresses (10.1xx.20.x) are virtual and left as they are.

Only two of these are pictures in the report (Figure 2 and Figure 3); the rest are cited by path.

| In report | File | What it shows | Source tab |
|---|---|---|---|
| path | iaas/hubctl-nodes.png | 16 spokes Ready, 1465/1977 MB each | Phase 2 |
| path | iaas/sched-spread.png | Placement mode active, spread policy | Phase 4 > Scheduler Logs |
| path | iaas/edge-status.png | Campus ports on <lab-pc>, allowed from campus WiFi and VPN ITS | Phase 2 |
| path | caas/tenant-run-container.png | A tenant runs nginx-web from the portal by itself | Phase 5 > Randi |
| path | paas/paas-deploy.png | paas deploy: 2 replicas on shared container hosts, campus URL | Phase 6 > Setup Autoscaling and Recovery |
| path | paas/r-5-apply-merge.png | paas-infra pipeline from the GitHub runner PC: apply after merge | Phase 6 > Setup Runner |
| Figure 2 | saas/taskspace-two-workspaces.png | Two customers, each in their own Taskspace workspace | Phase 7 |
| path | iaas/d2-meter-check.png | vdc_meter.py --check, one 5-min round | Phase 4 > Evidence Nanda |
| path | iaas/tenant-invoice.png | A tenant's own invoice (tenant-randi) | Phase 5 > Randi |
| path | iaas/auditor-metering.jpeg | Read-only auditor sees the provider's $0.40 | Phase 4 > Evidence Nanda |
| Figure 3 | paas/d4-scaling-graph.png | Autoscaling of tes: request rate, replicas, container hosts | Phase 6 > Setup Autoscaling and Recovery |
| path | saas/saas-scaling-graph.png | Taskspace autoscaling: 1 → 3 replicas, 3 → 5 hosts, and back | Phase 7 |
| path | saas/saas-app-metering.png | PaaS meters on app saas: 15,703 requests, 9.5 container-hours | Phase 7 |
| path | paas/d4-meter-check.txt | One meter round (excerpt): PaaS app container-hours and requests, SaaS usage per customer | Evidence Nanda 7.1 |
| path | paas/inv-tenant-paas-summary.md | tenant-paas invoice rows: L2 container-hours 6.0 = sum of L3 app container-hours 6.0 (transcribed) | Evidence Nanda 7.4 |
| path | laptop-pull/lp1-portal-unknown.png | 02:27, PC 4 pulled: paas-cp and paas-backup-1 Unknown, container hosts still Running | PaaS Fail Test |
| path | laptop-pull/lp2-stress-no-autoscale.png | 02:35: stress test on saas, 3,069 OK / 0 failed, saas stays at 1 replica (no autoscaler) | PaaS Fail Test |
| path | laptop-pull/lp3-infra-pipeline.png | 02:57: paas-infra apply, lost-vms.yml deletes the lost VMs and holds their addresses | PaaS Fail Test |
| path | laptop-pull/lp4-vms-rebuilt.png | 02:56: all six tenant-paas VMs Running again, new paas-cp | PaaS Fail Test |
| path | laptop-pull/lp5-autoscale-back.png | 03:00: second stress test, saas back to scaling (2 replicas) | PaaS Fail Test |
| path | laptop-pull/lp6-leftovers.png | 03:06: PC 4 back, check_for_leftover.sh finds the old VMs, lab-guest del removes them | Our Problem |
| path | laptop-pull/lp7-held-addresses.png | 03:08: held addresses lost-paas-cp, lost-paas-backup-1 before release | Our Problem |

Laptop-pull times are WIB (UTC+7). The campus IP in the address bar, the SSH commands and the stress-test URL is covered with <lab-pc>.
