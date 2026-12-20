#!/usr/bin/env python3
"""paas-backup: a backup worker of the PaaS, on a small VM of its own (site.yml makes two).

Every minute it asks the container service which PaaS databases exist and dumps each one with
pg_dump to this VM's disk: /var/lib/paas-backup/<tenant>/<database>/<time>-<container>.sql.gz.
When a lost database starts again, the control plane reads the newest dump back over SSH; its key
may run nothing but "paas-backup serve".

    paas-backup run                         the loop (the OpenRC service paas-backup)
    paas-backup serve                       for the control plane's SSH key, which asks for:
        newest TENANT DATABASE                the file name of the newest dump (nothing if none)
        send TENANT DATABASE FILE             that dump, as SQL

A new database is left alone for its first minutes (minimumAgeSeconds): the control plane fills
a database it starts again from the newest dump, and an empty dump must not get there first.
Settings: /etc/paas-backup/config.json. Python standard library only, plus pg_dump.
"""
import gzip
import json
import os
import shutil
import string
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

configPath = os.environ.get("PAAS_BACKUP_CONFIG", "/etc/paas-backup/config.json")
nameCharacters = string.ascii_lowercase + string.digits + "-"
fileCharacters = string.ascii_letters + string.digits + "-."
tokenLifetimeSeconds = 6 * 3600


def loadSettings():
    with open(configPath) as configFile:
        return json.load(configFile)


def log(message):
    print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {message}", flush=True)


def madeOf(text, allowedCharacters):
    return all(character in allowedCharacters for character in text)


def isName(text):
    return 1 <= len(text) <= 64 and madeOf(text, nameCharacters)


def isDumpFile(text):
    return text.endswith(".sql.gz") and not text.startswith(".") and madeOf(text, fileCharacters)


# ---------------------------------------------------------------- the container service
def callJson(url, token=None, form=None):
    data = urllib.parse.urlencode(form).encode() if form else None
    headers = {"Authorization": "Bearer " + token} if token else {}
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


class Account:
    def __init__(self, settings, username, password):
        self.settings = settings
        self.username = username
        self.password = password
        self.token = None
        self.loggedInAt = 0
        self.databasesBefore = None

    def currentToken(self):
        if self.token is None or time.time() - self.loggedInAt > tokenLifetimeSeconds:
            form = {"username": self.username, "password": self.password}
            self.token = callJson(self.settings["cloudApi"] + "/auth/token", form=form)["access_token"]
            self.loggedInAt = time.time()
        return self.token


def databaseContainers(settings, token):
    for container in callJson(settings["containerService"], token):
        env = container.get("env") or {}
        ports = container.get("ports") or []
        if env.get("PAAS_ROLE") != "database" or container.get("status") != "running":
            continue
        if not container.get("address") or not ports or not ports[0].get("host_port"):
            continue
        yield container


def ageInSeconds(container):
    created = datetime.strptime(container["created"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).total_seconds()


# ---------------------------------------------------------------- dumping
def folderOf(settings, tenant, database):
    return os.path.join(settings["dumpDirectory"], tenant, database)


def dumpDatabase(settings, container):
    env = container["env"]
    folder = folderOf(settings, container["tenant"], env["PAAS_APP"])
    os.makedirs(folder, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    finalPath = os.path.join(folder, f"{stamp}-{container['name']}.sql.gz")
    plainPath = finalPath + ".plain"
    command = [
        "pg_dump", "--no-owner", "--no-privileges",
        "--host", container["address"],
        "--port", str(container["ports"][0]["host_port"]),
        "--username", env["POSTGRES_USER"],
        "--dbname", env["POSTGRES_DB"],
    ]
    dumpEnv = dict(os.environ, PGPASSWORD=env["POSTGRES_PASSWORD"], PGCONNECT_TIMEOUT="10")

    try:
        with open(plainPath, "wb") as plainFile:
            result = subprocess.run(command, env=dumpEnv, stdout=plainFile, stderr=subprocess.PIPE, timeout=300)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode(errors="replace").strip()[-300:])

        with open(plainPath, "rb") as plainFile, gzip.open(finalPath + ".part", "wb") as dumpFile:
            shutil.copyfileobj(plainFile, dumpFile)
        os.replace(finalPath + ".part", finalPath)
    finally:
        for leftover in (plainPath, finalPath + ".part"):
            if os.path.exists(leftover):
                os.remove(leftover)

    pruneOldDumps(folder, settings["keepDumps"])
    return os.path.getsize(finalPath)


def dumpsIn(folder):
    if not os.path.isdir(folder):
        return []
    return sorted(name for name in os.listdir(folder) if isDumpFile(name))


def pruneOldDumps(folder, keep):
    dumps = dumpsIn(folder)
    for name in dumps[:max(0, len(dumps) - keep)]:
        os.remove(os.path.join(folder, name))


def backUpTenant(settings, account):
    found = list(databaseContainers(settings, account.currentToken()))
    if not found and account.databasesBefore != 0:
        log(f"{account.username}: no PaaS databases to dump")
    account.databasesBefore = len(found)

    dumped = []
    for container in found:
        if ageInSeconds(container) < settings["minimumAgeSeconds"]:
            continue

        name = container["env"]["PAAS_APP"]
        try:
            size = dumpDatabase(settings, container)
            dumped.append(f"{name} ({size // 1024} KB)")
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
            log(f"{container['tenant']}/{name}: dump failed: {error}")

    if dumped:
        log(f"dumped {', '.join(dumped)}")


def runForever():
    settings = loadSettings()
    accounts = [Account(settings, account["username"], account["password"]) for account in settings["accounts"]]
    log(f"backup worker: every {settings['intervalSeconds']} s, keeping {settings['keepDumps']} dumps per database")

    while True:
        startedAt = time.time()
        for account in accounts:
            try:
                backUpTenant(settings, account)
            except urllib.error.HTTPError as error:
                if error.code == 401:
                    account.token = None
                log(f"{account.username}: the container service answered {error.code}")
            except (urllib.error.URLError, OSError, ValueError, KeyError) as error:
                log(f"{account.username}: {error}")
        time.sleep(max(1, settings["intervalSeconds"] - (time.time() - startedAt)))


# ---------------------------------------------------------------- what the control plane may ask
def serve():
    settings = loadSettings()
    words = os.environ.get("SSH_ORIGINAL_COMMAND", "").split()

    if len(words) == 3 and words[0] == "newest" and isName(words[1]) and isName(words[2]):
        dumps = dumpsIn(folderOf(settings, words[1], words[2]))
        if dumps:
            print(dumps[-1])
        return

    if len(words) == 4 and words[0] == "send" and isName(words[1]) and isName(words[2]) and isDumpFile(words[3]):
        path = os.path.join(folderOf(settings, words[1], words[2]), words[3])
        with gzip.open(path, "rb") as dumpFile:
            shutil.copyfileobj(dumpFile, sys.stdout.buffer)
        return

    print("usage: newest TENANT DATABASE | send TENANT DATABASE FILE", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    if sys.argv[1:] == ["run"]:
        runForever()
    elif sys.argv[1:] == ["serve"]:
        serve()
    else:
        print("usage: paas-backup run | serve", file=sys.stderr)
        sys.exit(2)
