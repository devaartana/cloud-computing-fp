"""Keeps every app of the agent tenants running as declared: replaces broken containers, moves
everything off a container host that stopped answering (keeping the same campus port), points
apps at their database again when it moves, and keeps one spare host ready."""
import socket
import time
import traceback

from . import cloud, containers, restores, router, state
from .apps import (applyRouter, convergeApp, countForNextRelease, createManyContainers, createRouter,
                   findCampusPort, pointCampusPort, portPointsAt, removeContainers, replaceRouter, replicaSpec,
                   waitUntilHealthy, withReleaseNumber)
from .config import settings
from .databases import connectionInfo, databasePlanOf, recreateDatabase, startDatabaseAgain, workingDatabase
from .errors import PaasError
from .operations import isRunning, projectLock, recordEvent
from .sessions import agentAccounts

unansweredPasses = {}
emptySince = {}
maximumHosts = {}


def log(message):
    print(f"reconciler: {message}", flush=True)


def reconcileForever():
    while True:
        for agent in agentAccounts:
            try:
                reconcileTenant(agent.currentSession())
            except PaasError as error:
                if error.statusCode == 401:
                    agent.forgetSession()
                log(error.message)
            except Exception:
                traceback.print_exc()
        time.sleep(settings["reconcileSeconds"])


def reconcileTenant(session):
    containerList = containers.listContainers(session.token, withState=True)
    hosts = containers.listHosts(session.token)
    lostHosts = findLostHosts(hosts, containerList)

    for host in lostHosts:
        recoverLostHost(session, host, containerList)
    retried = retryPendingRestores(session)
    if lostHosts or retried:
        containerList = containers.listContainers(session.token, withState=True)
        hosts = containers.listHosts(session.token)

    projects = state.loadProjects(session, containerList=containerList)
    answeringHosts = {container["host"] for container in containerList if container.get("state") not in (None, "unknown")}

    for project in projects.values():
        lock = projectLock(session.tenant, project.name)
        if not lock.acquire(blocking=False):
            continue
        try:
            if project.kind == "database":
                repairDatabase(session, project, answeringHosts)
            else:
                repairApp(session, project, projects, answeringHosts)
        except PaasError as error:
            recordEvent(session.tenant, project.name, f"repair failed: {error.message}")
        finally:
            lock.release()

    manageHosts(session, hosts)


# ---------------------------------------------------------------- a host that stopped answering
def answersSsh(host):
    # An empty host has no container to ask, and the container service keeps placing new ones on it
    # even when its laptop is gone, so the control plane knocks on its SSH port itself.
    if not host.get("ip"):
        return True
    try:
        socket.create_connection((host["ip"], 22), timeout=5).close()
        return True
    except OSError:
        return False


def findLostHosts(hosts, containerList):
    lost = []
    for host in hosts:
        if host["status"] != "ready":
            continue
        onHost = [container for container in containerList
                  if container.get("host") == host["name"] and container.get("status") in ("running", "stopped", "error")]

        if onHost:
            silent = all(container.get("state") == "unknown" for container in onHost)
        else:
            silent = not answersSsh(host)

        if silent:
            unansweredPasses[host["name"]] = unansweredPasses.get(host["name"], 0) + 1
        else:
            unansweredPasses.pop(host["name"], None)
        if unansweredPasses.get(host["name"], 0) >= settings["lostHostChecks"]:
            unansweredPasses.pop(host["name"], None)
            lost.append(host)

    return lost


def recoverLostHost(session, host, containerList):
    lostContainers = [container for container in containerList if container.get("host") == host["name"]]
    if lostContainers:
        moving = f"moving {', '.join(container['name'] for container in lostContainers)} elsewhere"
    else:
        moving = "it was empty, but new containers would keep going there"
    recordEvent(session.tenant, "-", f"host {host['name']} stopped answering; {moving}")

    lostNames = {container["name"] for container in lostContainers}
    projectsBefore = state.loadProjects(session, containerList=containerList)
    plans = []
    for name in sorted({state.projectNameOf(container) for container in lostContainers if state.projectNameOf(container)}):
        before = projectsBefore[name]
        plans.append(databasePlanOf(before) if before.kind == "database" else appPlanOf(session, before, lostNames))

    removeContainers(session, lostContainers, log)

    try:
        jobId = containers.startHostDelete(session.token, host["name"])
        if jobId:
            containers.waitForJob(session.token, jobId, timeoutSeconds=300)
        recordEvent(session.tenant, "-", f"host {host['name']} taken out of service (its VM is deleted)")
        holdAddressOf(session, host)
    except PaasError as error:
        recordEvent(session.tenant, "-", f"host {host['name']} could not be taken out of service: {error.message}")

    for plan in plans:
        with projectLock(session.tenant, plan["name"]):
            restoreFromPlan(session, plan, f"could not move off {host['name']}")


def holdAddressOf(session, host):
    # If the laptop only lost its cable, the old VM still runs there with this address. Held as an
    # extra address, no new VM gets it, so the two cannot clash when the laptop is plugged in again.
    if not host.get("ip"):
        return
    try:
        cloud.holdAddress(session.token, host["ip"], f"lost-{host['name']}"[:32])
        recordEvent(session.tenant, "-", f"address {host['ip']} of {host['name']} held so no new VM gets it; release it "
                                         f"(DELETE /tenant/ips/{host['ip']}) once that laptop is back and its spokes restarted")
    except PaasError as error:
        recordEvent(session.tenant, "-", f"could not hold address {host['ip']} of {host['name']}: {error.message}")


def appPlanOf(session, before, lostNames):
    # everything needed to start the lost part of an app again, even if none of its containers is left
    return {
        "kind": "app",
        "name": before.name,
        "campusPort": findCampusPort(session, before),
        "autoscale": state.autoscaleOf(before),
        "newestRelease": (state.currentRelease(before) or {}).get("number", 0),
        "releases": [state.releaseOf(replica) for replica in before.replicas if replica["name"] in lostNames],
    }


def restoreApp(session, plan):
    name = plan["name"]
    now = state.loadProject(session, name) or state.Project(name)
    survivors = state.runningReplicas(now)
    routerContainer = state.workingRouter(now)

    if routerContainer is None:
        routerContainer = createRouter(session, now, plan["campusPort"], plan["autoscale"], log)
        applyRouter(session, routerContainer, survivors, log)
        pointCampusPort(session, routerContainer, plan["campusPort"], log)
        recordEvent(session.tenant, name, f"router moved to {routerContainer['host']}, same URL (campus port {plan['campusPort']})")

    if plan["releases"]:
        specs = [replicaSpec(name, release, plan["campusPort"]) for release in plan["releases"]]
        created, errors = createManyContainers(session, specs, log)
        healthy, unhealthy = waitUntilHealthy(created, plan["releases"][0]["healthPath"], log)
        applyRouter(session, routerContainer, survivors + created, log)
        recordEvent(session.tenant, name, f"replaced {len(created)} replica(s) lost with the host"
                                          + (f"; {len(errors)} could not start" if errors else ""))
        plan["releases"] = plan["releases"][:len(errors)]
        if errors:
            raise PaasError(409, f"{len(errors)} replica(s) could not start")


# ---------------------------------------------------------------- restores that failed: tried again every pass
def restoreFromPlan(session, plan, failure):
    firstTry = not restores.isPending(session.tenant, plan["name"])
    try:
        if plan["kind"] == "database":
            startDatabaseAgain(session, plan, log)
        else:
            restoreApp(session, plan)
    except PaasError as error:
        restores.remember(session.tenant, plan)
        if firstTry:
            recordEvent(session.tenant, plan["name"], f"{failure}: {error.message}; trying again every pass")
        else:
            log(f"{plan['name']}: still not restored: {error.message}")
        return False

    restores.forget(session.tenant, plan["name"])
    if not firstTry:
        recordEvent(session.tenant, plan["name"], "started again on a later try")
    return True


def isSuperseded(session, plan):
    # someone deployed or created it again since: what runs now wins over the plan
    now = state.loadProject(session, plan["name"])
    if now is None:
        return False
    if plan["kind"] == "database":
        return workingDatabase(now) is not None
    return (state.currentRelease(now) or {}).get("number", 0) > plan["newestRelease"]


def retryPendingRestores(session):
    retried = False
    for plan in restores.pendingFor(session.tenant):
        lock = projectLock(session.tenant, plan["name"])
        if not lock.acquire(blocking=False):
            continue
        try:
            if isSuperseded(session, plan):
                restores.forget(session.tenant, plan["name"])
                continue
            retried = True
            restoreFromPlan(session, plan, "could not be started again")
        finally:
            lock.release()
    return retried


# ---------------------------------------------------------------- everyday repairs
def isBroken(container, answeringHosts):
    if container.get("status") in ("creating", "deleting"):
        return False
    if container.get("status") in ("error", "stopped"):
        return True
    if container.get("state") in ("exited", "dead"):
        return True
    return container.get("state") == "unknown" and container.get("host") in answeringHosts


def repairApp(session, project, projects, answeringHosts):
    current = state.currentRelease(project)
    if current is None:
        return

    name = project.name
    routerContainer = state.workingRouter(project)
    if routerContainer is None or isBroken(routerContainer, answeringHosts):
        routerContainer = replaceRouter(session, project, state.autoscaleOf(project), log)
        recordEvent(session.tenant, name, f"router replaced on {routerContainer['host']}")

    broken = [replica for replica in project.replicas if isBroken(replica, answeringHosts)]
    if broken:
        specs = [replicaSpec(name, state.releaseOf(replica), state.campusPortOf(project)) for replica in broken]
        created, errors = createManyContainers(session, specs, log)
        healthy, unhealthy = waitUntilHealthy(created, current["healthPath"], log)

        keep = [replica for replica in state.runningReplicas(project) if replica not in broken] + created
        applyRouter(session, routerContainer, keep, log)
        removeContainers(session, broken, log)
        recordEvent(session.tenant, name, f"replaced {len(broken)} broken replica(s)")
        return

    if current["database"]:
        databaseProject = projects.get(current["database"])
        database = workingDatabase(databaseProject) if databaseProject else None
        info = connectionInfo(database) if database else None
        if info and current["env"].get("DATABASE_URL") != info["url"]:
            release = withReleaseNumber(dict(current, env=dict(current["env"], DATABASE_URL=info["url"])), current)
            recordEvent(session.tenant, name, f"database {current['database']} moved: rolling out the new DATABASE_URL")
            convergeApp(session, name, release, countForNextRelease(project), log)
            return

    running = state.runningReplicas(project)
    endpoints = [state.endpointOf(replica) for replica in running if state.endpointOf(replica)]
    if not router.isPublished(routerContainer["name"], endpoints):
        applyRouter(session, routerContainer, running, log)

    campusPort = state.campusPortOf(project)
    if campusPort and not portPointsAt(cloud.findPort(session.token, campusPort), routerContainer):
        pointCampusPort(session, routerContainer, campusPort, log)
        recordEvent(session.tenant, name, f"campus port {campusPort} pointed at the router again")


def repairDatabase(session, project, answeringHosts):
    database = project.databases[-1]
    if isBroken(database, answeringHosts):
        recreateDatabase(session, project, log)


# ---------------------------------------------------------------- container hosts
def hostLimit(session):
    if session.tenant not in maximumHosts:
        maximumHosts[session.tenant] = containers.serviceSettings(session.token)["max_hosts"]
    return maximumHosts[session.tenant]


def manageHosts(session, hosts):
    if isRunning(session.tenant):
        return

    now = time.time()
    readyHosts = [host for host in hosts if host["status"] == "ready"]
    startingHosts = [host for host in hosts if host["status"] in ("creating", "setting-up")]
    emptyHosts = [host for host in readyHosts if not host["containers"] and not host["stacks"]]
    emptyNames = {host["name"] for host in emptyHosts}

    for name in list(emptySince):
        if name not in emptyNames:
            del emptySince[name]
    for host in emptyHosts:
        emptySince.setdefault(host["name"], now)

    countedHosts = [host for host in hosts if host["status"] != "deleting"]
    if not startingHosts and len(emptyHosts) < settings["spareHosts"] and len(countedHosts) < hostLimit(session):
        containers.startHostCreate(session.token)
        recordEvent(session.tenant, "-", "adding a spare container host")

    extra = len(emptyHosts) - settings["spareHosts"]
    idleLongest = sorted(emptyHosts, key=lambda host: emptySince[host["name"]])
    for host in idleLongest[:max(0, extra)]:
        if now - emptySince[host["name"]] >= settings["hostIdleSeconds"]:
            containers.startHostDelete(session.token, host["name"])
            emptySince.pop(host["name"], None)
            recordEvent(session.tenant, "-", f"removing idle container host {host['name']}")

    for host in hosts:
        if host["status"] == "error" and not host["containers"] and not host["stacks"]:
            containers.startHostDelete(session.token, host["name"])
            recordEvent(session.tenant, "-", f"removing broken container host {host['name']}")
