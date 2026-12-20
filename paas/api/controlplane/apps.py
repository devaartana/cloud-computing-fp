"""Apps: replicas behind one router and one campus port. Every change is a converge: compare what
should run (a release and a replica count) with what runs, and change only the difference."""
import secrets
import string
import time
from concurrent.futures import ThreadPoolExecutor

from . import cloud, containers, restores, router, state
from .config import settings
from .errors import PaasError
from .operations import recordEvent

lettersAndDigits = string.ascii_letters + string.digits
nameCharacters = string.ascii_lowercase + string.digits + "-"
imageCharacters = lettersAndDigits + "._/:@-"
envKeyCharacters = lettersAndDigits + "_"
healthPathCharacters = lettersAndDigits + "._~/?=&%-"
nameAlphabet = string.ascii_lowercase + string.digits
maximumReplicas = 20


# ---------------------------------------------------------------- checks
def madeOf(text, allowedCharacters):
    return all(character in allowedCharacters for character in text)


def isProjectName(name):
    return (
        isinstance(name, str)
        and 1 <= len(name) <= 20
        and name[0] in string.ascii_lowercase
        and not name.endswith("-")
        and madeOf(name, nameCharacters)
    )


def isImageName(image):
    return (
        isinstance(image, str)
        and 1 <= len(image) <= 200
        and image[0] in lettersAndDigits
        and madeOf(image, imageCharacters)
    )


def isEnvKey(key):
    return (
        isinstance(key, str)
        and 1 <= len(key) <= 64
        and (key[0] in string.ascii_letters or key[0] == "_")
        and madeOf(key, envKeyCharacters)
    )


def isHealthPath(path):
    return (
        isinstance(path, str)
        and path.startswith("/")
        and len(path) <= 201
        and madeOf(path, healthPathCharacters)
    )


def checkProjectName(name):
    if not isProjectName(name):
        raise PaasError(422, "name: a-z, 0-9 and -, starting with a letter, at most 20 characters")


def checkReplicaCount(value):
    try:
        count = int(value)
    except (TypeError, ValueError):
        raise PaasError(422, "replicas: a whole number")
    if not 1 <= count <= maximumReplicas:
        raise PaasError(422, f"replicas: 1 to {maximumReplicas}")
    return count


def checkCampusPort(value):
    if value in (None, ""):
        return None
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise PaasError(422, "campusPort: a whole number, e.g. 47002")
    if not 1 <= port <= 65535:
        raise PaasError(422, "campusPort: a port of the cluster's tenant-port range (47000-47999 by default)")
    return port


def checkEnv(env):
    if not isinstance(env, dict):
        raise PaasError(422, "env: {\"KEY\": \"value\"}")
    for key, value in env.items():
        if not isEnvKey(key) or key.startswith("PAAS_"):
            raise PaasError(422, f"env: {key} is not a valid name (PAAS_ is reserved)")
        if not isinstance(value, str) or len(value) > 4096:
            raise PaasError(422, f"env: the value of {key} must be text, at most 4096 characters")


def requireProject(session, name, kind, withState=False):
    project = state.loadProject(session, name, withState)
    if project is None:
        raise PaasError(404, f"no {kind} called {name}")
    if project.kind != kind:
        raise PaasError(409, f"{name} is a {project.kind}, not an {kind}" if kind == "app" else f"{name} is an {project.kind}, not a {kind}")
    return project


def requireRelease(project):
    current = state.currentRelease(project)
    if current is None:
        raise PaasError(409, f"{project.name} has no release yet: deploy it first")
    return current


# ---------------------------------------------------------------- releases
def buildRelease(request, current):
    try:
        image = request.get("image") or (current["image"] if current else None)
        port = int(request.get("port") or (current["port"] if current else 80))
        memoryMb = int(request.get("memoryMb") or (current["memoryMb"] if current else settings["replicaMemoryMb"]))
        cpus = float(request.get("cpus") or (current["cpus"] if current else settings["replicaCpus"]))
    except (TypeError, ValueError):
        raise PaasError(422, "port and memoryMb are whole numbers, cpus is a number")

    healthPath = request.get("healthPath") or (current["healthPath"] if current else "/")
    env = dict(current["env"]) if current else {}
    env.update(request.get("env") or {})

    if not isImageName(image):
        raise PaasError(422, "image: a public image such as nginx:alpine or ghcr.io/org/app:1.2")
    if not 1 <= port <= 65535:
        raise PaasError(422, "port: 1-65535, the port the app listens on inside its container")
    if not 32 <= memoryMb <= 4096 or not 0.1 <= cpus <= 4:
        raise PaasError(422, "memoryMb: 32-4096, cpus: 0.1-4")
    if not isHealthPath(healthPath):
        raise PaasError(422, "healthPath: a path such as / or /health")
    checkEnv(env)

    release = {
        "image": image,
        "port": port,
        "memoryMb": memoryMb,
        "cpus": cpus,
        "env": env,
        "healthPath": healthPath,
        "database": current["database"] if current else "",
    }
    return withReleaseNumber(release, current)


def withReleaseNumber(release, current):
    if current is None:
        release.update(number=1, previousImage="")
    elif state.sameSettings(release, current):
        release.update(number=current["number"], previousImage=current["previousImage"])
    else:
        release["number"] = current["number"] + 1
        release["previousImage"] = current["image"] if current["image"] != release["image"] else current["previousImage"]
    return release


# ---------------------------------------------------------------- containers
def newContainerName(projectName, kind=""):
    return f"{projectName}-{kind}" + "".join(secrets.choice(nameAlphabet) for _ in range(5))


def replicaSpec(appName, release, campusPort):
    env = dict(release["env"])
    env.update({
        "PAAS_APP": appName,
        "PAAS_ROLE": "replica",
        "PAAS_RELEASE": str(release["number"]),
        "PAAS_HEALTH_PATH": release["healthPath"],
    })

    if campusPort:
        env["PAAS_CAMPUS_PORT"] = str(campusPort)
    if release["previousImage"]:
        env["PAAS_PREVIOUS_IMAGE"] = release["previousImage"]
    if release["database"]:
        env["PAAS_DATABASE"] = release["database"]

    return {
        "name": newContainerName(appName),
        "image": release["image"],
        "env": env,
        "ports": [release["port"]],
        "expose": "internal",
        "cpus": release["cpus"],
        "mem_mb": release["memoryMb"],
    }


def createContainer(session, spec, log, attempts=2):
    # A second attempt rides out short failures of the tenant network, e.g. an image pull that
    # failed because DNS was down for a moment while the cluster added or removed a VM.
    for attempt in range(1, attempts + 1):
        log(f"starting {spec['name']} ({spec['image']})")
        jobId = containers.startCreate(session.token, spec)
        try:
            containers.waitForJob(session.token, jobId)
            break
        except PaasError as error:
            log(f"{spec['name']} did not start: {error.message}")
            deleteJobId = containers.startDelete(session.token, spec["name"])
            if attempt == attempts:
                raise
            if deleteJobId:
                containers.waitForJob(session.token, deleteJobId, timeoutSeconds=120)
            time.sleep(5)
            log(f"trying {spec['name']} again")

    created = containers.getContainer(session.token, spec["name"])
    if created is None or created["status"] != "running":
        raise PaasError(409, f"{spec['name']} did not start: {(created or {}).get('error')}")
    log(f"{spec['name']} runs on {created['host']} at {state.endpointOf(created)}")
    return created


def createManyContainers(session, specs, log):
    created, errors = [], []
    if not specs:
        return created, errors
    with ThreadPoolExecutor(max_workers=len(specs)) as pool:
        futures = [pool.submit(createContainer, session, spec, log) for spec in specs]

    for future in futures:
        try:
            created.append(future.result())
        except PaasError as error:
            errors.append(error)
    return created, errors


def removeContainers(session, containerList, log):
    started = []
    for container in containerList:
        try:
            jobId = containers.startDelete(session.token, container["name"])
        except PaasError as error:
            log(f"could not remove {container['name']}: {error.message}")
            continue
        if jobId:
            log(f"removing {container['name']}")
            started.append((container["name"], jobId))

    for name, jobId in started:
        try:
            containers.waitForJob(session.token, jobId, timeoutSeconds=300)
        except PaasError as error:
            log(f"removing {name}: {error.message}")


def waitUntilHealthy(replicas, healthPath, log):
    pending = {state.endpointOf(replica): replica for replica in replicas}
    healthy = []
    deadline = time.time() + settings["healthTimeoutSeconds"]

    while pending and time.time() < deadline:
        for endpoint in list(pending):
            statusCode = router.probe(endpoint, healthPath)
            if router.isHealthyAnswer(statusCode):
                replica = pending.pop(endpoint)
                healthy.append(replica)
                log(f"{replica['name']} answers HTTP {statusCode} on {healthPath}")
        if pending:
            time.sleep(3)

    for replica in pending.values():
        log(f"{replica['name']} did not answer on {healthPath} within {settings['healthTimeoutSeconds']} s")
    return healthy, list(pending.values())


# ---------------------------------------------------------------- router and campus port
def applyRouter(session, routerContainer, replicas, log):
    endpoints = [state.endpointOf(replica) for replica in replicas if state.endpointOf(replica)]
    result = router.applyConfig(session, routerContainer["name"], endpoints)
    log(f"router {routerContainer['name']}: {len(endpoints)} replica(s), {result}")


def portPointsAt(port, routerContainer):
    routerPortList = routerContainer.get("ports") or [{}]
    return (
        port is not None
        and port["port"] == routerPortList[0].get("host_port")
        and routerContainer.get("address") in (port.get("address"), port.get("target"))
    )


def routerPorts(ports, project):
    return [port for port in ports if any(portPointsAt(port, routerContainer) for routerContainer in project.routers)]


def findCampusPort(session, project):
    # An app's first router starts before its campus port is opened, so only the replicas carry
    # the number. An app without replicas (a first deploy that failed) is found by where its port points.
    campusPort = state.campusPortOf(project)
    if campusPort or not project.routers:
        return campusPort

    found = routerPorts(cloud.listPorts(session.token), project)
    return found[0]["campus_port"] if found else None


def pointCampusPort(session, routerContainer, campusPort, log, strict=False):
    # strict: the port was asked for in this deploy, so it is that port or an error, never another one
    target = routerContainer["host"]
    hostPort = routerContainer["ports"][0]["host_port"]

    if campusPort:
        existing = cloud.findPort(session.token, campusPort)
        if portPointsAt(existing, routerContainer):
            return existing
        if existing:
            cloud.closePort(session.token, campusPort)
        try:
            opened = cloud.openPort(session.token, target, hostPort, campusPort)
        except PaasError as error:
            if strict:
                raise PaasError(409, f"campus port {campusPort} cannot be used: {error.message}")
            log(f"campus port {campusPort} is not available ({error.message}); taking a new one")
            opened = cloud.openPort(session.token, target, hostPort)
    else:
        opened = cloud.openPort(session.token, target, hostPort)

    log(f"campus port {opened['campus_port']} -> {target}:{hostPort} ({opened['connect']})")
    return opened


def createRouter(session, project, campusPort, autoscale, log):
    spec = router.routerSpec(project.name, newContainerName(project.name, "rt"), campusPort, autoscale)
    routerContainer = createContainer(session, spec, log)
    project.routers.append(routerContainer)
    return routerContainer


def replaceRouter(session, project, autoscale, log):
    campusPort = findCampusPort(session, project)
    oldRouters = list(project.routers)
    newRouter = createRouter(session, project, campusPort, autoscale, log)
    applyRouter(session, newRouter, state.runningReplicas(project), log)
    pointCampusPort(session, newRouter, campusPort, log)
    removeContainers(session, oldRouters, log)
    project.routers = [newRouter]
    return newRouter


def urlFor(session, campusPort):
    port = cloud.findPort(session.token, campusPort) if campusPort else None
    return f"http://{port['connect']}" if port else None


# ---------------------------------------------------------------- converge
def convergeApp(session, name, release, desiredCount, log, requestedCampusPort=None):
    project = state.loadProject(session, name) or state.Project(name)
    changed = False
    campusPort = findCampusPort(session, project)
    if requestedCampusPort and campusPort and campusPort != requestedCampusPort:
        raise PaasError(409, f"{name} already has campus port {campusPort}; to move it to {requestedCampusPort}, "
                             f"delete the app and deploy it again")
    campusPort = campusPort or requestedCampusPort

    strict = bool(requestedCampusPort)
    routerContainer = state.workingRouter(project)
    if routerContainer is None:
        routerContainer = createRouter(session, project, campusPort, state.autoscaleOf(project), log)
        try:
            campusPort = pointCampusPort(session, routerContainer, campusPort, log, strict)["campus_port"]
        except PaasError:
            removeContainers(session, [routerContainer], log)   # it carries the refused number
            raise
        changed = True
    elif campusPort is None or (requestedCampusPort and not portPointsAt(cloud.findPort(session.token, campusPort), routerContainer)):
        campusPort = pointCampusPort(session, routerContainer, campusPort, log, strict)["campus_port"]

    leftovers = [replica for replica in project.replicas if replica["status"] in ("error", "stopped")]
    leftovers += [other for other in project.routers if other is not routerContainer and other["status"] != "creating"]
    if leftovers:
        removeContainers(session, leftovers, log)
        changed = True

    replicas = state.runningReplicas(project)
    outdated = [replica for replica in replicas if not state.sameSettings(state.releaseOf(replica), release)]
    upToDate = [replica for replica in replicas if replica not in outdated]

    extra = len(replicas) - desiredCount
    if extra > 0:
        victims = (outdated + upToDate[::-1])[:extra]
        replicas = [replica for replica in replicas if replica not in victims]
        outdated = [replica for replica in outdated if replica not in victims]
        applyRouter(session, routerContainer, replicas, log)
        removeContainers(session, victims, log)
        recordEvent(session.tenant, name, f"scaled down to {len(replicas)} replica(s)")
        changed = True

    missing = desiredCount - len(replicas)
    if missing > 0:
        specs = [replicaSpec(name, release, campusPort) for _ in range(missing)]
        created, errors = createManyContainers(session, specs, log)
        healthy, unhealthy = waitUntilHealthy(created, release["healthPath"], log)
        if unhealthy and (replicas or healthy):
            removeContainers(session, unhealthy, log)
            unhealthyKept = []
        else:
            unhealthyKept = unhealthy

        replicas = replicas + healthy + unhealthyKept
        applyRouter(session, routerContainer, replicas, log)
        if healthy or unhealthyKept:
            recordEvent(session.tenant, name, f"scaled up to {len(replicas)} replica(s)")
        changed = True
        if errors or unhealthy:
            raise PaasError(409, f"{len(errors) + len(unhealthy)} new replica(s) did not start or did not answer on "
                                 f"{release['healthPath']}; see: paas logs {name}")

    for oldReplica in outdated:
        newReplica = createContainer(session, replicaSpec(name, release, campusPort), log)
        healthy, unhealthy = waitUntilHealthy([newReplica], release["healthPath"], log)
        if unhealthy:
            removeContainers(session, [newReplica], log)
            raise PaasError(409, f"release {release['number']} did not answer on {release['healthPath']}; "
                                 f"the old replicas keep serving (see: paas logs {name})")

        replicas = [replica for replica in replicas if replica is not oldReplica] + [newReplica]
        applyRouter(session, routerContainer, replicas, log)
        time.sleep(2)
        removeContainers(session, [oldReplica], log)
        changed = True

    if outdated:
        recordEvent(session.tenant, name, f"release {release['number']} ({release['image']}) rolled out to {len(replicas)} replica(s)")

    endpoints = [state.endpointOf(replica) for replica in replicas if state.endpointOf(replica)]
    if not router.isPublished(routerContainer["name"], endpoints):
        applyRouter(session, routerContainer, replicas, log)

    url = urlFor(session, campusPort)
    if changed:
        log(f"{name} release {release['number']}: {len(replicas)} replica(s) at {url}")
    return {"changed": changed, "url": url, "release": release["number"], "replicas": len(replicas)}


def countForNextRelease(project):
    if project is None:
        return 1
    return len([replica for replica in project.replicas if replica["status"] in ("running", "creating")]) or 1


# ---------------------------------------------------------------- the commands
def deployApp(session, name, request, log):
    checkProjectName(name)
    restores.forget(session.tenant, name)
    project = state.loadProject(session, name)
    if project and project.kind != "app":
        raise PaasError(409, f"{name} is a {project.kind}")

    current = state.currentRelease(project) if project else None
    release = buildRelease(request, current)
    if request.get("replicas"):
        desiredCount = checkReplicaCount(request["replicas"])
    else:
        desiredCount = countForNextRelease(project)

    requestedCampusPort = checkCampusPort(request.get("campusPort"))
    log(f"deploying {name}: release {release['number']} ({release['image']}), {desiredCount} replica(s)")
    return convergeApp(session, name, release, desiredCount, log, requestedCampusPort)


def scaleApp(session, name, replicaCount, log):
    project = requireProject(session, name, "app")
    current = requireRelease(project)
    return convergeApp(session, name, current, checkReplicaCount(replicaCount), log)


def changeEnv(session, name, changes, log):
    project = requireProject(session, name, "app")
    current = requireRelease(project)

    setValues = changes.get("set") or {}
    checkEnv(setValues)
    env = dict(current["env"])
    env.update(setValues)
    for key in changes.get("unset") or []:
        env.pop(key, None)

    release = withReleaseNumber(dict(current, env=env), current)
    if release["number"] == current["number"]:
        return {"changed": False}
    log(f"new env for {name}: release {release['number']}")
    return convergeApp(session, name, release, countForNextRelease(project), log)


def rollbackApp(session, name, log):
    project = requireProject(session, name, "app")
    current = requireRelease(project)
    if not current["previousImage"]:
        raise PaasError(409, f"{name} has no previous image to go back to")

    release = withReleaseNumber(dict(current, image=current["previousImage"]), current)
    log(f"rolling {name} back to {current['previousImage']}")
    return convergeApp(session, name, release, countForNextRelease(project), log)


def setAutoscale(session, name, autoscale, log):
    project = requireProject(session, name, "app")
    if autoscale is not None:
        try:
            autoscale = {"min": int(autoscale["min"]), "max": int(autoscale["max"]), "rps": float(autoscale["rps"])}
        except (KeyError, TypeError, ValueError):
            raise PaasError(422, "autoscale: min and max replicas (whole numbers) and rps (requests per second per replica)")
        if not 1 <= autoscale["min"] <= autoscale["max"] <= maximumReplicas or autoscale["rps"] <= 0:
            raise PaasError(422, f"autoscale: 1 <= min <= max <= {maximumReplicas}, rps above 0")

    if state.autoscaleOf(project) == autoscale:
        return {"changed": False}
    replaceRouter(session, project, autoscale, log)
    if autoscale:
        recordEvent(session.tenant, name, f"autoscaling on: {autoscale['min']}-{autoscale['max']} replicas, {autoscale['rps']} req/s each")
    else:
        recordEvent(session.tenant, name, "autoscaling off")
    return {"changed": True}


def deleteApp(session, name, log):
    if restores.isPending(session.tenant, name):
        restores.forget(session.tenant, name)
        if state.loadProject(session, name) is None:
            recordEvent(session.tenant, name, "deleted (it was waiting to be started again)")
            return {"changed": True}

    project = requireProject(session, name, "app")
    campusPorts = {state.campusPortOf(project)}
    campusPorts.update(port["campus_port"] for port in routerPorts(cloud.listPorts(session.token), project))

    for campusPort in sorted(port for port in campusPorts if port):
        cloud.closePort(session.token, campusPort)
        log(f"closed campus port {campusPort}")

    removeContainers(session, project.routers + project.replicas, log)
    recordEvent(session.tenant, name, "deleted")
    return {"changed": True}


# ---------------------------------------------------------------- reading
def containerSummary(container):
    if container is None:
        return None
    return {
        "name": container["name"],
        "host": container.get("host"),
        "endpoint": state.endpointOf(container),
        "status": container.get("status"),
        "state": container.get("state"),
        "image": container.get("image"),
        "release": int(state.envOf(container).get("PAAS_RELEASE", "0")) or None,
        "created": container.get("created"),
    }


def appInfo(session, name):
    project = requireProject(session, name, "app", withState=True)
    current = state.currentRelease(project) or {}
    campusPort = findCampusPort(session, project)
    return {
        "name": name,
        "kind": "app",
        "url": urlFor(session, campusPort),
        "campusPort": campusPort,
        "image": current.get("image"),
        "release": current.get("number"),
        "previousImage": current.get("previousImage") or None,
        "port": current.get("port"),
        "memoryMb": current.get("memoryMb"),
        "cpus": current.get("cpus"),
        "healthPath": current.get("healthPath"),
        "database": current.get("database") or None,
        "autoscale": state.autoscaleOf(project),
        "replicas": [containerSummary(replica) for replica in project.replicas],
        "router": containerSummary(project.routers[-1] if project.routers else None),
    }


def appEnv(session, name):
    project = requireProject(session, name, "app")
    current = state.currentRelease(project)
    return current["env"] if current else {}


def logsOf(session, containerName, tail):
    try:
        return containers.containerLogs(session.token, containerName, tail)
    except PaasError as error:
        return f"0000-00-00T00:00:00Z (no logs: {error.message})"


def appLogs(session, name, tail, includeRouter):
    project = requireProject(session, name, "app")
    targets = project.replicas + (project.routers if includeRouter else [])
    if not targets:
        return []

    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        texts = list(pool.map(lambda container: (container["name"], logsOf(session, container["name"], tail)), targets))

    lines = []
    for containerName, text in texts:
        for line in text.splitlines():
            stamp, _, message = line.partition(" ")
            if message.startswith("PAAS_REQUESTS"):
                continue
            lines.append((stamp, containerName, message))

    lines.sort()
    return [f"{stamp[:19].replace('T', ' ')} {containerName}  {message}" for stamp, containerName, message in lines[-tail:]]


def listProjects(session):
    projects = state.loadProjects(session)
    ports = {port["campus_port"]: port for port in cloud.listPorts(session.token)}

    rows = []
    for project in sorted(projects.values(), key=lambda item: item.name):
        if project.kind == "database":
            database = project.databases[-1]
            rows.append({"name": project.name, "kind": "database", "status": database["status"], "image": database["image"], "url": None})
            continue

        current = state.currentRelease(project)
        port = ports.get(state.campusPortOf(project)) or next(iter(routerPorts(ports.values(), project)), None)
        running = len(state.runningReplicas(project))
        rows.append({
            "name": project.name,
            "kind": "app",
            "status": f"{running}/{len(project.replicas)} running",
            "image": current["image"] if current else None,
            "url": f"http://{port['connect']}" if port else None,
        })

    for plan in restores.pendingFor(session.tenant):
        if plan["name"] not in projects:
            image = plan["releases"][0]["image"] if plan.get("releases") else f"postgres:{plan.get('version')}-alpine"
            rows.append({"name": plan["name"], "kind": plan["kind"], "status": "waiting to start again", "image": image, "url": None})

    return sorted(rows, key=lambda row: row["name"])


def hostsView(session):
    hosts = containers.listHosts(session.token)
    projectOf = {container["name"]: state.projectNameOf(container) for container in containers.listContainers(session.token)}

    rows = []
    for host in hosts:
        rows.append({
            "name": host["name"],
            "status": host["status"],
            "memoryMb": host["mem_mb"],
            "freeMb": host["free_mb"],
            "containers": [{"name": name, "project": projectOf.get(name)} for name in host["containers"]],
        })

    return rows
