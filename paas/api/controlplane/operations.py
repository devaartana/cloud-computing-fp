import collections
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone

from .errors import PaasError

keepOperationsSeconds = 3600

operations = {}
operationsLock = threading.Lock()
projectLocks = {}
events = collections.deque(maxlen=5000)


def timestamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def projectLock(tenant, projectName):
    with operationsLock:
        return projectLocks.setdefault((tenant, projectName), threading.Lock())


def recordEvent(tenant, projectName, message):
    event = {"time": timestamp(), "tenant": tenant, "project": projectName, "message": message}
    events.append(event)
    print(f"{event['time']} {tenant}/{projectName}: {message}", flush=True)


def listEvents(tenant, projectName=None, limit=100):
    selected = [event for event in list(events) if event["tenant"] == tenant and projectName in (None, event["project"])]
    return selected[-limit:]


def isRunning(tenant, projectName=None):
    with operationsLock:
        return any(
            operation["status"] == "running" and operation["tenant"] == tenant
            and projectName in (None, operation["project"])
            for operation in operations.values()
        )


def publicView(operation):
    view = {key: value for key, value in operation.items() if key != "endedAt"}
    view["log"] = list(operation["log"])
    return view


def forgetOldOperations():
    cutoff = time.time() - keepOperationsSeconds
    for operationId in [key for key, value in operations.items() if value["endedAt"] and value["endedAt"] < cutoff]:
        del operations[operationId]


def startOperation(session, kind, projectName, work, *arguments):
    operation = {
        "id": uuid.uuid4().hex[:12],
        "tenant": session.tenant,
        "username": session.username,
        "kind": kind,
        "project": projectName,
        "status": "running",
        "changed": False,
        "log": [],
        "error": None,
        "result": None,
        "created": timestamp(),
        "ended": None,
        "endedAt": None,
    }

    def log(message):
        operation["log"].append(f"{timestamp()} {message}")

    def run():
        try:
            with projectLock(session.tenant, projectName):
                result = work(session, projectName, *arguments, log) or {}

            operation["result"] = result
            operation["changed"] = result.get("changed", True)
            operation["status"] = "succeeded"
            log("done" if operation["changed"] else "unchanged: nothing to do")
        except PaasError as error:
            operation["status"] = "failed"
            operation["error"] = error.message
            log("failed: " + error.message)
        except Exception as error:
            traceback.print_exc()
            operation["status"] = "failed"
            operation["error"] = f"{error.__class__.__name__}: {error}"
            log("failed: " + operation["error"])
        finally:
            operation["ended"] = timestamp()
            operation["endedAt"] = time.time()

    with operationsLock:
        forgetOldOperations()
        operations[operation["id"]] = operation

    threading.Thread(target=run, name=f"{kind}-{projectName}", daemon=True).start()
    return publicView(operation)


def getOperation(session, operationId):
    with operationsLock:
        operation = operations.get(operationId)
    if operation is None or operation["tenant"] != session.tenant:
        raise PaasError(404, f"no operation {operationId}")
    return publicView(operation)
