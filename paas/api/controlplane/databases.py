"""Managed PostgreSQL: one postgres container per database project, reachable from the apps of the
tenant. `attach` gives an app its DATABASE_URL; if the database moves, the reconciler updates it."""
import secrets
import string

from . import backups, restores, state
from .apps import (checkProjectName, convergeApp, countForNextRelease, createContainer, madeOf,
                   newContainerName, removeContainers, requireProject, requireRelease, withReleaseNumber)
from .config import settings
from .errors import PaasError
from .operations import recordEvent

databaseUser = "app"


def databaseSpec(name, version, password):
    return {
        "name": newContainerName(name, "pg"),
        "image": f"postgres:{version}-alpine",
        "env": {
            "POSTGRES_USER": databaseUser,
            "POSTGRES_PASSWORD": password,
            "POSTGRES_DB": name.replace("-", "_"),
            "PAAS_APP": name,
            "PAAS_ROLE": "database",
        },
        "ports": [5432],
        "expose": "internal",
        "cpus": settings["databaseCpus"],
        "mem_mb": settings["databaseMemoryMb"],
    }


def versionOf(container):
    return container["image"].split(":", 1)[1].split("-", 1)[0]


def workingDatabase(project):
    running = [database for database in project.databases if database["status"] == "running"]
    return running[-1] if running else None


def connectionInfo(container):
    env = state.envOf(container)
    endpoint = state.endpointOf(container)
    if endpoint is None:
        return None
    host, port = endpoint.split(":")

    return {
        "host": host,
        "port": int(port),
        "user": env["POSTGRES_USER"],
        "password": env["POSTGRES_PASSWORD"],
        "database": env["POSTGRES_DB"],
        "url": f"postgresql://{env['POSTGRES_USER']}:{env['POSTGRES_PASSWORD']}@{endpoint}/{env['POSTGRES_DB']}",
    }


def createDatabase(session, name, request, log):
    checkProjectName(name)
    restores.forget(session.tenant, name)
    project = state.loadProject(session, name)
    if project and project.kind != "database":
        raise PaasError(409, f"{name} is an app")
    if project and workingDatabase(project):
        return {"changed": False}

    version = str(request.get("version") or "16")
    if not (1 <= len(version) <= 2 and madeOf(version, string.digits)):
        raise PaasError(422, "version: a PostgreSQL major version such as 16")

    if project:
        removeContainers(session, project.databases, log)
    created = createContainer(session, databaseSpec(name, version, secrets.token_hex(16)), log)
    recordEvent(session.tenant, name, f"database created (postgres {version}) on {created['host']}")
    return {"changed": True}


def databaseInfo(session, name):
    project = requireProject(session, name, "database", withState=True)
    database = project.databases[-1]
    info = connectionInfo(database) or {}

    users = []
    for other in state.loadProjects(session).values():
        current = state.currentRelease(other) if other.kind == "app" else None
        if current and current["database"] == name:
            users.append(other.name)

    dumps = backups.newestDumps(session.tenant, name)
    newestDump = f"{dumps[0][0]} on {dumps[0][1]['name']}" if dumps else None

    return dict(info, name=name, kind="database", image=database["image"], status=database["status"],
                state=database.get("state"), container=database["name"], containerHost=database.get("host"),
                attachedApps=users, newestDump=newestDump)


def deleteDatabase(session, name, log):
    if restores.isPending(session.tenant, name):
        restores.forget(session.tenant, name)
        if state.loadProject(session, name) is None:
            recordEvent(session.tenant, name, "database deleted (it was waiting to be started again)")
            return {"changed": True}

    project = requireProject(session, name, "database")
    removeContainers(session, project.databases, log)
    recordEvent(session.tenant, name, "database deleted")
    return {"changed": True}


def attachDatabase(session, appName, databaseName, log):
    databaseProject = requireProject(session, databaseName, "database")
    database = workingDatabase(databaseProject)
    if database is None:
        raise PaasError(409, f"database {databaseName} is not running")

    project = requireProject(session, appName, "app")
    current = requireRelease(project)

    env = dict(current["env"], DATABASE_URL=connectionInfo(database)["url"])
    release = withReleaseNumber(dict(current, env=env, database=databaseName), current)
    if release["number"] == current["number"]:
        return {"changed": False}

    log(f"attaching {databaseName} to {appName}: DATABASE_URL set")
    return convergeApp(session, appName, release, countForNextRelease(project), log)


def databasePlanOf(project):
    old = project.databases[-1]
    return {"kind": "database", "name": project.name, "version": versionOf(old),
            "password": state.envOf(old)["POSTGRES_PASSWORD"]}


def startDatabaseAgain(session, plan, log):
    # the same password as before, so the dump and the apps' DATABASE_URL still fit
    created = createContainer(session, databaseSpec(plan["name"], plan["version"], plan["password"]), log)

    restoredFrom = backups.restoreNewest(session.tenant, plan["name"], connectionInfo(created), log)
    if restoredFrom:
        recordEvent(session.tenant, plan["name"], f"database started again on {created['host']} "
                                                  f"with its newest dump ({restoredFrom})")
    else:
        recordEvent(session.tenant, plan["name"], f"database started again on {created['host']}, "
                                                  "empty: no dump of it could be restored")
    return created


def recreateDatabase(session, project, log):
    created = startDatabaseAgain(session, databasePlanOf(project), log)
    removeContainers(session, project.databases, log)
    project.databases = [created]
    return created
