"""The HTTP API the paas CLI talks to. Changes answer 202 with an operation to follow."""
from flask import Flask, Response, jsonify, request

from . import apps, autoscaler, databases, router, sessions
from .errors import PaasError
from .operations import getOperation, listEvents, startOperation

webApp = Flask("paas")


@webApp.errorhandler(PaasError)
def handlePaasError(error):
    return jsonify({"detail": error.message}), error.statusCode


@webApp.errorhandler(404)
def handleNotFound(error):
    return jsonify({"detail": "not found"}), 404


@webApp.errorhandler(405)
def handleWrongMethod(error):
    return jsonify({"detail": "method not allowed"}), 405


def requestBody():
    body = request.get_json(silent=True)
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise PaasError(422, "the body must be a JSON object")
    return body


def accepted(operation):
    return jsonify({"operation": operation}), 202


def integerArgument(name, default, lowest, highest):
    try:
        value = int(request.args.get(name, default))
    except ValueError:
        raise PaasError(422, f"{name}: a whole number")
    return max(lowest, min(value, highest))


# ---------------------------------------------------------------- access
@webApp.get("/api/health")
def healthRoute():
    return jsonify({"ok": True, "service": "paas"})


@webApp.post("/api/login")
def loginRoute():
    body = requestBody()
    session = sessions.logIn(body.get("username", ""), body.get("password", ""))
    return jsonify({"token": session.token, "username": session.username, "tenant": session.tenant})


@webApp.get("/api/whoami")
def whoAmIRoute():
    session = sessions.requestSession()
    return jsonify({"username": session.username, "tenant": session.tenant})


# ---------------------------------------------------------------- projects and apps
@webApp.get("/api/projects")
def listProjectsRoute():
    return jsonify(apps.listProjects(sessions.requestSession()))


@webApp.get("/api/apps/<name>")
def appInfoRoute(name):
    return jsonify(apps.appInfo(sessions.requestSession(), name))


@webApp.post("/api/apps/<name>/deploy")
def deployRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "deploy", name, apps.deployApp, requestBody()))


@webApp.post("/api/apps/<name>/scale")
def scaleRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "scale", name, apps.scaleApp, requestBody().get("replicas")))


@webApp.get("/api/apps/<name>/logs")
def logsRoute(name):
    session = sessions.requestSession()
    tail = integerArgument("tail", 100, 1, 2000)
    includeRouter = request.args.get("router") == "true"
    return jsonify({"lines": apps.appLogs(session, name, tail, includeRouter)})


@webApp.get("/api/apps/<name>/env")
def envRoute(name):
    return jsonify({"env": apps.appEnv(sessions.requestSession(), name)})


@webApp.patch("/api/apps/<name>/env")
def changeEnvRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "env", name, apps.changeEnv, requestBody()))


@webApp.post("/api/apps/<name>/rollback")
def rollbackRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "rollback", name, apps.rollbackApp))


@webApp.put("/api/apps/<name>/autoscale")
def autoscaleRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "autoscale-settings", name, apps.setAutoscale, requestBody()))


@webApp.delete("/api/apps/<name>/autoscale")
def autoscaleOffRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "autoscale-settings", name, apps.setAutoscale, None))


@webApp.get("/api/apps/<name>/metrics")
def metricsRoute(name):
    session = sessions.requestSession()
    return Response(autoscaler.metricsCsv(session.tenant, name), mimetype="text/csv")


@webApp.delete("/api/apps/<name>")
def deleteAppRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "delete", name, apps.deleteApp))


# ---------------------------------------------------------------- databases
@webApp.post("/api/databases/<name>")
def createDatabaseRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "database-create", name, databases.createDatabase, requestBody()))


@webApp.get("/api/databases/<name>")
def databaseInfoRoute(name):
    return jsonify(databases.databaseInfo(sessions.requestSession(), name))


@webApp.delete("/api/databases/<name>")
def deleteDatabaseRoute(name):
    session = sessions.requestSession()
    return accepted(startOperation(session, "database-delete", name, databases.deleteDatabase))


@webApp.post("/api/databases/<name>/attach")
def attachDatabaseRoute(name):
    session = sessions.requestSession()
    appName = requestBody().get("app", "")
    return accepted(startOperation(session, "database-attach", appName, databases.attachDatabase, name))


# ---------------------------------------------------------------- platform
@webApp.get("/api/hosts")
def hostsRoute():
    return jsonify(apps.hostsView(sessions.requestSession()))


@webApp.get("/api/events")
def eventsRoute():
    session = sessions.requestSession()
    limit = integerArgument("limit", 100, 1, 1000)
    return jsonify(listEvents(session.tenant, request.args.get("project"), limit))


@webApp.get("/api/operations/<operationId>")
def operationRoute(operationId):
    return jsonify(getOperation(sessions.requestSession(), operationId))


@webApp.get("/internal/routers/<routerName>/config")
def routerConfigRoute(routerName):
    config = router.publishedConfig(routerName)
    if config is None:
        return Response("unknown router\n", status=404, mimetype="text/plain")
    return Response(config, mimetype="text/plain")
