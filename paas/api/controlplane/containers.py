import time

from .config import settings
from .errors import PaasError
from .remote import callService


def callContainerService(method, path, token, **options):
    return callService("container service", settings["containerService"], method, path, token, **options)


def listContainers(token, withState=False):
    return callContainerService("GET", "?state=true" if withState else "", token, timeout=120)


def getContainer(token, name):
    return callContainerService("GET", f"/{name}", token, allowNotFound=True)


def startCreate(token, spec):
    return callContainerService("POST", "", token, body=spec)["job"]


def startDelete(token, name):
    answer = callContainerService("DELETE", f"/{name}", token, allowNotFound=True)
    return answer["job"] if answer else None


def containerLogs(token, name, tail=100):
    answer = callContainerService("GET", f"/{name}/logs?tail={tail}", token, timeout=60)
    return answer.get("logs") or ""


def runInContainer(token, name, word):
    # The deployed vdc-host helper only accepts a command of exactly one word, so routers
    # carry small one-word scripts (paas-sync) instead of taking arguments.
    answer = callContainerService("POST", f"/{name}/exec", token, body={"command": [word]}, timeout=90)
    return answer["exit_code"], answer["output"]


def listHosts(token):
    return callContainerService("GET", "/hosts", token)


def startHostCreate(token):
    return callContainerService("POST", "/hosts", token)["job"]


def startHostDelete(token, name):
    answer = callContainerService("DELETE", f"/hosts/{name}", token, allowNotFound=True)
    return answer["job"] if answer else None


def serviceSettings(token):
    return callContainerService("GET", "/config", token)


def waitForJob(token, jobId, timeoutSeconds=1500):
    deadline = time.time() + timeoutSeconds
    while time.time() < deadline:
        job = callContainerService("GET", f"/jobs/{jobId}", token)
        if job["state"] == "finished":
            return job
        if job["state"] in ("failed", "unknown"):
            raise PaasError(409, job.get("error") or f"job {jobId} failed")
        time.sleep(3)
    raise PaasError(504, f"job {jobId} did not finish in {timeoutSeconds} s")
