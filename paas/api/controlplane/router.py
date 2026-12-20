"""The nginx router in front of each app: its config, its container and its request counter.

The router pulls its config from the control plane (GET /internal/routers/<name>/config): at
boot, every 30 s, and when the control plane runs `paas-sync` in it through the container service.
Every 10 s it writes "PAAS_REQUESTS <total>" to its log; the autoscaler and the meter read that.
"""
import base64
import threading
from datetime import datetime

import requests

from . import containers
from .config import settings
from .errors import PaasError

configTemplate = """UPSTREAM_BLOCK
server
{
    listen 80;
    access_log off;
    client_max_body_size 20m;

    location = /__paas/status
    {
        stub_status;
        allow 127.0.0.1;
        deny all;
    }

    location /
    {
LOCATION_BODY
    }
}
"""

proxyLocationBody = """        proxy_pass http://replicas;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_connect_timeout 3s;
        proxy_next_upstream error timeout http_502 http_503 http_504;"""

noReplicasLocationBody = """        return 503 "no replicas are running\\n";"""

bootTemplate = """CONF=/etc/nginx/conf.d/paas.conf
cat > /usr/local/bin/paas-sync <<'SYNC'
#!/bin/sh
wget -q -T 5 -O /tmp/paas.conf.new "$PAAS_CONFIG_URL" || { echo "control plane unreachable"; exit 2; }
if cmp -s /tmp/paas.conf.new /etc/nginx/conf.d/paas.conf; then echo unchanged; exit 0; fi
cp /etc/nginx/conf.d/paas.conf /tmp/paas.conf.old 2>/dev/null
cp /tmp/paas.conf.new /etc/nginx/conf.d/paas.conf
if nginx -t -q 2>/dev/null; then nginx -s reload 2>/dev/null; echo applied; exit 0; fi
cp /tmp/paas.conf.old /etc/nginx/conf.d/paas.conf
echo "rejected: nginx -t failed"
exit 3
SYNC
chmod 755 /usr/local/bin/paas-sync
rm -f /etc/nginx/conf.d/default.conf
[ -f $CONF ] || echo DEFAULT_CONFIG_BASE64 | base64 -d > $CONF
(
  n=0
  while true
  do
    sleep 10
    n=$((n + 1))
    r=$(wget -qO- http://127.0.0.1/__paas/status 2>/dev/null | awk 'NR==3 {print $3}')
    [ -n "$r" ] && echo "PAAS_REQUESTS $((r - n))"
    [ $((n % 3)) -eq 0 ] && /usr/local/bin/paas-sync | grep -v unchanged
  done
) &
/usr/local/bin/paas-sync
exec nginx -g 'daemon off;'
"""

startCommand = ["sh", "-c", "echo \"$PAAS_BOOT\" | base64 -d > /usr/local/bin/paas-boot && exec sh /usr/local/bin/paas-boot"]

publishedConfigs = {}
publishedConfigsLock = threading.Lock()


def renderConfig(endpoints):
    if not endpoints:
        return configTemplate.replace("UPSTREAM_BLOCK\n", "").replace("LOCATION_BODY", noReplicasLocationBody)

    servers = "".join(f"    server {endpoint} max_fails=2 fail_timeout=10s;\n" for endpoint in sorted(endpoints))
    upstreamBlock = "upstream replicas\n{\n" + servers + "    keepalive 16;\n}\n"
    return configTemplate.replace("UPSTREAM_BLOCK", upstreamBlock).replace("LOCATION_BODY", proxyLocationBody)


def bootScript():
    defaultConfig = base64.b64encode(renderConfig([]).encode()).decode()
    return bootTemplate.replace("DEFAULT_CONFIG_BASE64", defaultConfig)


def configUrlOf(routerName):
    return f"{settings['routerControlUrl']}/internal/routers/{routerName}/config"


def routerSpec(appName, routerName, campusPort, autoscale):
    env = {
        "PAAS_APP": appName,
        "PAAS_ROLE": "router",
        "PAAS_BOOT": base64.b64encode(bootScript().encode()).decode(),
        "PAAS_CONFIG_URL": configUrlOf(routerName),
    }

    if campusPort:
        env["PAAS_CAMPUS_PORT"] = str(campusPort)
    if autoscale:
        env["PAAS_AUTOSCALE"] = f"{autoscale['min']},{autoscale['max']},{autoscale['rps']}"

    return {
        "name": routerName,
        "image": settings["routerImage"],
        "command": startCommand,
        "env": env,
        "ports": [80],
        "expose": "internal",
        "cpus": settings["routerCpus"],
        "mem_mb": settings["routerMemoryMb"],
    }


def publishConfig(routerName, endpoints):
    with publishedConfigsLock:
        publishedConfigs[routerName] = renderConfig(endpoints)


def publishedConfig(routerName):
    with publishedConfigsLock:
        return publishedConfigs.get(routerName)


def isPublished(routerName, endpoints):
    return publishedConfig(routerName) == renderConfig(endpoints)


def applyConfig(session, routerName, endpoints):
    publishConfig(routerName, endpoints)
    exitCode, output = containers.runInContainer(session.token, routerName, "paas-sync")
    if exitCode != 0:
        raise PaasError(409, f"router {routerName} did not load its config: {output.strip()}")
    return output.strip()


def probe(endpoint, healthPath):
    try:
        return requests.get(f"http://{endpoint}{healthPath}", timeout=3, allow_redirects=False).status_code
    except requests.RequestException:
        return None


def isHealthyAnswer(statusCode):
    return statusCode is not None and statusCode < 500


def secondsOf(logTimestamp):
    return datetime.fromisoformat(logTimestamp[:26].rstrip("Z") + "+00:00").timestamp()


def latestRequestCount(session, routerName):
    """(seconds, total requests) from the router's newest PAAS_REQUESTS line, or None."""
    text = containers.containerLogs(session.token, routerName, tail=40)
    for line in reversed(text.splitlines()):
        parts = line.split()
        if len(parts) == 3 and parts[1] == "PAAS_REQUESTS":
            return secondsOf(parts[0]), int(parts[2])
    return None
