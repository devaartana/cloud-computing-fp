"""What exists, read back from the container service. Every PaaS container carries
PAAS_APP (its project) and PAAS_ROLE (replica, router or database) in its env."""
from . import containers, router

releaseSettingKeys = ("image", "port", "memoryMb", "cpus", "env", "healthPath", "database")


class Project:
    def __init__(self, name):
        self.name = name
        self.replicas = []
        self.routers = []
        self.databases = []

    @property
    def kind(self):
        return "database" if self.databases else "app"


def envOf(container):
    return container.get("env") or {}


def projectNameOf(container):
    return envOf(container).get("PAAS_APP")


def roleOf(container):
    return envOf(container).get("PAAS_ROLE")


def loadProjects(session, withState=False, containerList=None):
    if containerList is None:
        containerList = containers.listContainers(session.token, withState)

    projects = {}
    for container in sorted(containerList, key=lambda item: item.get("created") or ""):
        name = projectNameOf(container)
        if not name or container.get("status") == "deleting":
            continue

        project = projects.setdefault(name, Project(name))
        role = roleOf(container)
        if role == "replica":
            project.replicas.append(container)
        elif role == "router":
            project.routers.append(container)
        elif role == "database":
            project.databases.append(container)

    return projects


def loadProject(session, name, withState=False):
    return loadProjects(session, withState).get(name)


def userEnvOf(container):
    return {key: value for key, value in envOf(container).items() if not key.startswith("PAAS_")}


def endpointOf(container):
    ports = container.get("ports") or []
    if not container.get("address") or not ports or not ports[0].get("host_port"):
        return None
    return f"{container['address']}:{ports[0]['host_port']}"


def releaseOf(container):
    env = envOf(container)
    ports = container.get("ports") or [{"port": 80}]
    return {
        "image": container["image"],
        "port": ports[0]["port"],
        "memoryMb": container["mem_mb"],
        "cpus": container["cpus"],
        "env": userEnvOf(container),
        "healthPath": env.get("PAAS_HEALTH_PATH", "/"),
        "database": env.get("PAAS_DATABASE", ""),
        "number": int(env.get("PAAS_RELEASE", "1")),
        "previousImage": env.get("PAAS_PREVIOUS_IMAGE", ""),
    }


def sameSettings(firstRelease, secondRelease):
    return all(firstRelease[key] == secondRelease[key] for key in releaseSettingKeys)


def currentRelease(project):
    candidates = [replica for replica in project.replicas if replica.get("status") != "error"] or project.replicas
    if not candidates:
        return None
    newest = max(candidates, key=lambda replica: (releaseOf(replica)["number"], replica.get("created") or ""))
    return releaseOf(newest)


def runningReplicas(project):
    return [replica for replica in project.replicas if replica.get("status") == "running"]


def campusPortOf(project):
    for container in list(reversed(project.routers)) + project.replicas + project.databases:
        value = envOf(container).get("PAAS_CAMPUS_PORT")
        if value:
            return int(value)
    return None


def autoscaleOf(project):
    for routerContainer in reversed(project.routers):
        value = envOf(routerContainer).get("PAAS_AUTOSCALE")
        if value:
            minimum, maximum, targetRps = value.split(",")
            return {"min": int(minimum), "max": int(maximum), "rps": float(targetRps)}
    return None


def asksThisControlPlane(routerContainer):
    # A router asks the control plane's address for its replica list. One made by an earlier paas-cp
    # (a rebuilt VM has a new address) can never load a new list, so it counts as not working.
    return envOf(routerContainer).get("PAAS_CONFIG_URL") == router.configUrlOf(routerContainer["name"])


def workingRouter(project):
    working = [routerContainer for routerContainer in project.routers
               if routerContainer.get("status") == "running" and asksThisControlPlane(routerContainer)]
    return working[-1] if working else None
