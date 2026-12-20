import threading

from waitress import serve

from . import autoscaler, reconciler
from .config import settings
from .sessions import agentAccounts
from .web import webApp


def main():
    if settings["backgroundLoops"]:
        threading.Thread(target=reconciler.reconcileForever, name="reconciler", daemon=True).start()
        threading.Thread(target=autoscaler.autoscaleForever, name="autoscaler", daemon=True).start()
    tenants = ", ".join(agent.username for agent in agentAccounts) or "none"
    print(f"paas control plane on {settings['bindHost']}:{settings['bindPort']}; loops for: {tenants}", flush=True)
    serve(webApp, host=settings["bindHost"], port=settings["bindPort"], threads=16, ident="paas")


main()
