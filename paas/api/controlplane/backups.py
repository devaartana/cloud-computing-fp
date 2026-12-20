"""The dumps the backup workers keep (paas/backup): every minute each worker dumps every PaaS
database to its own disk. When a lost database starts again, its newest dump goes back in, before
any app is pointed at it. The workers are reached over SSH with a key that can only ask for dumps."""
import os
import subprocess
import time

from .config import settings


def sshCommand(worker, words):
    return [
        "ssh", "-i", settings["backupKey"],
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=5",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", f"UserKnownHostsFile={settings['backupKnownHosts']}",
        "-o", f"HostKeyAlias={worker['name']}-{worker['incarnation']}",
        f"backup@{worker['address']}",
        " ".join(words),
    ]


def newestDumps(tenant, database):
    """[(file, worker)] of the workers that answer, newest first (file names start with the time)."""
    found = []
    for worker in settings["backupWorkers"]:
        try:
            answer = subprocess.run(sshCommand(worker, ["newest", tenant, database]),
                                    capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            continue
        fileName = answer.stdout.strip()
        if answer.returncode == 0 and fileName:
            found.append((fileName, worker))
    return sorted(found, key=lambda item: item[0], reverse=True)


def psqlCommand(info, *extra):
    return ["psql", "--no-psqlrc", "--quiet", "--host", info["host"], "--port", str(info["port"]),
            "--username", info["user"], "--dbname", info["database"], *extra]


def psqlEnv(info):
    return dict(os.environ, PGPASSWORD=info["password"], PGCONNECT_TIMEOUT="5")


def waitUntilReady(info, timeoutSeconds=120):
    # a new postgres container answers on its port only after its first start-up is done
    deadline = time.time() + timeoutSeconds
    while time.time() < deadline:
        check = subprocess.run(psqlCommand(info, "--command", "select 1"), env=psqlEnv(info),
                               capture_output=True, timeout=30)
        if check.returncode == 0:
            return True
        time.sleep(3)
    return False


def restoreNewest(tenant, database, info, log):
    """Loads the newest dump into the (new, empty) database; says which one, or None."""
    if not settings["backupWorkers"]:
        return None

    candidates = newestDumps(tenant, database)
    if not candidates:
        log(f"no dump of {database} on the backup workers")
        return None
    if not waitUntilReady(info):
        log(f"{database} did not accept connections in time, so nothing was restored")
        return None

    for fileName, worker in candidates:
        log(f"restoring {database} from {fileName} on {worker['name']}")
        sender = subprocess.Popen(sshCommand(worker, ["send", tenant, database, fileName]), stdout=subprocess.PIPE)
        loader = subprocess.run(psqlCommand(info, "--single-transaction", "--set", "ON_ERROR_STOP=1"),
                                stdin=sender.stdout, env=psqlEnv(info), capture_output=True, text=True, timeout=600)
        sender.stdout.close()
        sent = sender.wait(timeout=60) == 0

        if sent and loader.returncode == 0:
            return f"{fileName} from {worker['name']}"
        log(f"restoring from {worker['name']} failed: {loader.stderr.strip()[-300:]}")

    return None
