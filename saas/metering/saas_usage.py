#!/usr/bin/env python3
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

VALID_METRICS = ("api_requests", "tasks_created", "tasks_completed")
CONTAINER_SERVICE = os.environ.get("CONTAINER_SERVICE", "http://127.0.0.1:8091/addon/containers").rstrip("/")
STATE_PATH = os.environ.get(
    "SAAS_METER_STATE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "saas_usage_state.json"),
)


def http_json(url, token, timeout=30):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def discover_candidates():
    explicit_url = os.environ.get("SAAS_URL", "").strip()
    if explicit_url:
        tenant = os.environ.get("SAAS_TENANT", "tenant-paas").strip() or "tenant-paas"
        return [(tenant, explicit_url.rstrip("/"))]

    vdc_token = os.environ.get("VDC_TOKEN", "").strip()
    if not vdc_token:
        raise SystemExit("saas_usage.py: set SAAS_URL or run through vdc_meter.py (VDC_TOKEN)")

    containers = http_json(CONTAINER_SERVICE, vdc_token, timeout=60)
    preferred_app = os.environ.get("SAAS_APP", "").strip()

    def matches(c):
        if c.get("status") != "running":
            return False
        env = c.get("env") or {}
        app = env.get("PAAS_APP", "")
        if preferred_app:
            return app == preferred_app
        if app in ("taskspace", "saas"):
            return True
        return "METERING_API_TOKEN" in env

    replicas = []
    routers = []
    for c in containers:
        if not matches(c):
            continue
        ports = c.get("ports") or []
        addr = c.get("address")
        host_port = ports[0].get("host_port") if ports else None
        if not addr or not host_port:
            continue
        entry = (c["tenant"], f"http://{addr}:{host_port}")
        role = (c.get("env") or {}).get("PAAS_ROLE")
        if role == "replica":
            replicas.append(entry)
        else:
            routers.append(entry)
    return replicas + routers


def fetch_all_tenants(base_url, token):
    tenants = []
    period = None
    cursor = None
    while True:
        qs = "limit=100"
        if cursor:
            qs += "&cursor=" + urllib.parse.quote(cursor)
        data = http_json(f"{base_url}/api/metrics?{qs}", token, timeout=30)
        period = data.get("period") or period
        tenants.extend(data.get("tenants") or [])
        cursor = data.get("nextCursor")
        if not cursor:
            break
    return period, tenants


def load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def save_state(state):
    parent = os.path.dirname(os.path.abspath(STATE_PATH))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, STATE_PATH)


def main():
    metric = sys.argv[1] if len(sys.argv) > 1 else "api_requests"
    if metric not in VALID_METRICS:
        raise SystemExit(f"saas_usage.py: unknown metric {metric!r}; choose from {', '.join(VALID_METRICS)}")

    token = os.environ.get("SAAS_METERING_TOKEN", "").strip()
    if not token:
        raise SystemExit("saas_usage.py: set SAAS_METERING_TOKEN (Taskspace METERING_API_TOKEN)")

    candidates = discover_candidates()
    if not candidates:
        return

    cloud_tenant = None
    period = None
    tenants = None
    last_err = None
    for tenant, base_url in candidates:
        try:
            period, tenants = fetch_all_tenants(base_url, token)
            cloud_tenant = tenant
            break
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last_err = exc
            continue

    if tenants is None:
        raise SystemExit(f"saas_usage.py: could not reach Taskspace /api/metrics ({last_err})")

    all_state = load_state()
    prev = all_state.get(metric)
    if not isinstance(prev, dict):
        prev = {}

    curr = {}
    output = []
    for item in tenants:
        tid = str(item.get("tenantId") or "").strip()
        if not tid:
            continue
        total = int((item.get("metrics") or {}).get(metric, 0))
        key = f"{period}/{tid}"
        curr[key] = total
        before = int(prev.get(key, 0))
        delta = total - before if total >= before else total
        short_id = tid.split("-")[0]
        output.append((cloud_tenant, f"saas:{short_id}", delta))

    for row in sorted(output):
        print(row[0], row[1], row[2])

    all_state[metric] = curr
    save_state(all_state)


if __name__ == "__main__":
    main()
