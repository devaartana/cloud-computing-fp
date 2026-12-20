"""Restores that failed, kept until a later reconciler pass gets them done. An app's settings live
only on its containers, so if a lost host took all of them and the first restore failed too (for
instance onto another host of the same laptop that was not known to be dead yet), this is the
only place that still knows the app. Kept in a file, so a restart of the control plane does not
forget it; only the control plane reads it, as it holds the apps' env (their secrets too).

    app:      {"kind": "app", "name", "campusPort", "autoscale", "newestRelease", "releases": [...]}
    database: {"kind": "database", "name", "version", "password"}
"""
import json
import os
import threading

from .config import settings

fileLock = threading.Lock()


def keyOf(tenant, name):
    return f"{tenant}/{name}"


def loadAll():
    try:
        with open(settings["pendingRestoresFile"]) as pendingFile:
            return json.load(pendingFile)
    except (FileNotFoundError, ValueError):
        return {}


def saveAll(pending):
    path = settings["pendingRestoresFile"]
    descriptor = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as pendingFile:
        json.dump(pending, pendingFile, indent=2)
    os.replace(path + ".tmp", path)


def isPending(tenant, name):
    with fileLock:
        return keyOf(tenant, name) in loadAll()


def pendingFor(tenant):
    with fileLock:
        return [plan for plan in loadAll().values() if plan["tenant"] == tenant]


def remember(tenant, plan):
    with fileLock:
        pending = loadAll()
        pending[keyOf(tenant, plan["name"])] = dict(plan, tenant=tenant)
        saveAll(pending)


def forget(tenant, name):
    with fileLock:
        pending = loadAll()
        if pending.pop(keyOf(tenant, name), None) is not None:
            saveAll(pending)
