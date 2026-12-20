"""Scaling by request rate: every few seconds, read each autoscaled app's request counter from
its router, work out requests per second, and ask for ceil(rate / target) replicas within min-max.
Up at once; down one replica at a time after the rate has been low for a while."""
import collections
import math
import os
import time
import traceback

from . import apps, containers, router, state
from .config import settings
from .errors import PaasError
from .operations import isRunning, recordEvent, startOperation, timestamp
from .sessions import agentAccounts

lastReadings = {}
recentRates = {}
lowSince = {}
history = collections.defaultdict(lambda: collections.deque(maxlen=20000))
csvHeader = "time,requestsPerSecond,replicas,hosts\n"


def autoscaleForever():
    while True:
        for agent in agentAccounts:
            try:
                autoscaleTenant(agent.currentSession())
            except PaasError as error:
                if error.statusCode == 401:
                    agent.forgetSession()
                print(f"autoscaler: {error.message}", flush=True)
            except Exception:
                traceback.print_exc()
        time.sleep(settings["autoscaleSeconds"])


def autoscaleTenant(session):
    projects = state.loadProjects(session)
    hostCount = len([host for host in containers.listHosts(session.token) if host["status"] == "ready"])

    for project in projects.values():
        autoscale = state.autoscaleOf(project)
        routerContainer = state.workingRouter(project)
        if project.kind != "app" or autoscale is None or routerContainer is None:
            continue

        rate = measureRate(session, routerContainer["name"])
        if rate is None:
            continue

        running = len(state.runningReplicas(project))
        recordSample(session.tenant, project.name, rate, running, hostCount)
        decide(session, project.name, autoscale, rate, running)


def measureRate(session, routerName):
    reading = router.latestRequestCount(session, routerName)
    if reading is None:
        return None

    previous = lastReadings.get(routerName)
    lastReadings[routerName] = reading
    rates = recentRates.setdefault(routerName, collections.deque(maxlen=3))

    if previous is None or reading[0] <= previous[0]:
        return sum(rates) / len(rates) if rates else None
    if reading[1] < previous[1]:
        rates.clear()
        return None
    rates.append((reading[1] - previous[1]) / (reading[0] - previous[0]))
    return sum(rates) / len(rates)


def decide(session, name, autoscale, rate, running):
    key = (session.tenant, name)
    wanted = math.ceil(rate / autoscale["rps"]) if rate > 0 else autoscale["min"]
    wanted = max(autoscale["min"], min(autoscale["max"], wanted))

    if wanted > running:
        lowSince.pop(key, None)
        startScaling(session, name, wanted, f"{rate:.1f} req/s needs {wanted} replica(s) at {autoscale['rps']:g} req/s each")
    elif wanted < running:
        since = lowSince.setdefault(key, time.time())
        if time.time() - since >= settings["scaleDownDelaySeconds"]:
            lowSince.pop(key, None)
            startScaling(session, name, running - 1, f"{rate:.1f} req/s for {settings['scaleDownDelaySeconds']} s: one replica fewer")
    else:
        lowSince.pop(key, None)


def startScaling(session, name, replicaCount, reason):
    if isRunning(session.tenant, name):
        return
    recordEvent(session.tenant, name, f"autoscaler: {reason} -> {replicaCount}")
    startOperation(session, "autoscale", name, apps.scaleApp, replicaCount)


def recordSample(tenant, name, rate, replicas, hosts):
    line = f"{timestamp()},{rate:.2f},{replicas},{hosts}\n"
    history[(tenant, name)].append(line)

    directory = os.path.join(settings["metricsDirectory"], tenant)
    try:
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, f"{name}.csv")
        isNew = not os.path.exists(path)
        with open(path, "a") as csvFile:
            if isNew:
                csvFile.write(csvHeader)
            csvFile.write(line)
    except OSError:
        pass


def metricsCsv(tenant, name):
    path = os.path.join(settings["metricsDirectory"], tenant, f"{name}.csv")
    if os.path.exists(path):
        with open(path) as csvFile:
            return csvFile.read()
    return csvHeader + "".join(history[(tenant, name)])
