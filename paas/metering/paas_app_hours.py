#!/usr/bin/env python3
"""A command metric for vdc_meter.py: container-hours per PaaS project (kind gauge).

Prints one line per project: TENANT app:<project> <running containers>. vdc_meter.py multiplies
the gauge by time, so each app is billed for its replicas and router, and each database for its
container. Summed over the projects of a tenant this equals the tenant's container count (the
`count` metric of vdc-containers' examples/containers.py), so the levels add up.

    "command": "python3 /path/to/paas/metering/paas_app_hours.py"

vdc_meter.py sets VDC_TOKEN (its login). CONTAINER_SERVICE is the container service, by default
http://127.0.0.1:8091/addon/containers (the meter runs on the lab PC). Standard library only.
"""
import collections
import json
import os
import urllib.request

containerService = os.environ.get("CONTAINER_SERVICE", "http://127.0.0.1:8091/addon/containers")


def listContainers():
    request = urllib.request.Request(containerService, headers={"Authorization": "Bearer " + os.environ["VDC_TOKEN"]})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def main():
    counts = collections.Counter()
    for container in listContainers():
        project = (container.get("env") or {}).get("PAAS_APP")
        if project and container.get("status") == "running":
            counts[(container["tenant"], project)] += 1

    for (tenant, project), count in sorted(counts.items()):
        print(tenant, f"app:{project}", count)


if __name__ == "__main__":
    main()
