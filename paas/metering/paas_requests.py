#!/usr/bin/env python3
"""A command metric for vdc_meter.py: HTTP requests per PaaS app since the last round (kind amount).

Every app's router writes "PAAS_REQUESTS <total>" to its log every 10 seconds. This script reads
the newest such line of each router through the container service's logs API, compares it with
the total it saw in the previous round (kept in a small state file) and prints
TENANT app:<project> <requests since then>. A router that restarted counts from zero again; a
router that could not be read this round keeps its last total, so its requests count next round.

    "command": "python3 /path/to/paas/metering/paas_requests.py"

vdc_meter.py sets VDC_TOKEN. CONTAINER_SERVICE as for paas_app_hours.py; PAAS_METER_STATE is the
state file (default: paas_requests_state.json next to this script). Standard library only.
"""
import collections
import json
import os
import sys
import urllib.error
import urllib.request

containerService = os.environ.get("CONTAINER_SERVICE", "http://127.0.0.1:8091/addon/containers")
statePath = os.environ.get("PAAS_METER_STATE",
                           os.path.join(os.path.dirname(os.path.abspath(__file__)), "paas_requests_state.json"))


def callContainerService(path):
    request = urllib.request.Request(containerService + path, headers={"Authorization": "Bearer " + os.environ["VDC_TOKEN"]})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def latestTotal(tenant, routerName):
    logs = callContainerService(f"/{routerName}/logs?tail=40&tenant={tenant}").get("logs") or ""
    for line in reversed(logs.splitlines()):
        parts = line.split()
        if len(parts) == 3 and parts[1] == "PAAS_REQUESTS":
            return int(parts[2])
    return None


def loadState():
    try:
        with open(statePath) as stateFile:
            return json.load(stateFile)
    except (FileNotFoundError, ValueError):
        return {}


def saveState(totals):
    with open(statePath, "w") as stateFile:
        json.dump(totals, stateFile, indent=2)


def main():
    previousTotals = loadState()
    currentTotals = {}
    usage = collections.Counter()

    for container in callContainerService(""):
        env = container.get("env") or {}
        if env.get("PAAS_ROLE") != "router" or container.get("status") != "running":
            continue

        key = f"{container['tenant']}/{container['name']}"
        try:
            total = latestTotal(container["tenant"], container["name"])
        except (urllib.error.URLError, OSError, ValueError) as error:
            print(f"skipped {key} this round: {error}", file=sys.stderr)
            total = None

        if total is None:
            if key in previousTotals:
                currentTotals[key] = previousTotals[key]
            continue

        currentTotals[key] = total
        before = previousTotals.get(key, 0)
        usage[(container["tenant"], env["PAAS_APP"])] += total - before if total >= before else total

    for (tenant, project), count in sorted(usage.items()):
        print(tenant, f"app:{project}", count)
    saveState(currentTotals)


if __name__ == "__main__":
    main()
