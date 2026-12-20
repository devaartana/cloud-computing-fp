import json
import os

defaultSettings = {
    "cloudApi": "http://127.0.0.1:36100",
    "containerService": "http://127.0.0.1:8080/addon/containers",
    "routerControlUrl": "http://127.0.0.1:8000",
    "bindHost": "0.0.0.0",
    "bindPort": 8000,
    "agentAccounts": [],
    "backgroundLoops": True,
    "reconcileSeconds": 20,
    "autoscaleSeconds": 10,
    "scaleDownDelaySeconds": 60,
    "lostHostChecks": 3,
    "spareHosts": 1,
    "hostIdleSeconds": 120,
    "healthTimeoutSeconds": 180,
    "replicaMemoryMb": 256,
    "replicaCpus": 0.5,
    "routerImage": "nginx:alpine",
    "routerMemoryMb": 64,
    "routerCpus": 0.25,
    "databaseMemoryMb": 256,
    "databaseCpus": 0.5,
    "metricsDirectory": "/var/lib/paas/metrics",
    "backupWorkers": [],
    "backupKey": "/var/lib/paas/.ssh/id_backup",
    "backupKnownHosts": "/var/lib/paas/.ssh/known_hosts",
    "pendingRestoresFile": "/var/lib/paas/pending-restores.json",
}


def loadSettings():
    loaded = dict(defaultSettings)
    configPath = os.environ.get("PAAS_CONFIG", "/etc/paas/config.json")
    if os.path.exists(configPath):
        with open(configPath) as configFile:
            loaded.update(json.load(configFile))
    return loaded


settings = loadSettings()
