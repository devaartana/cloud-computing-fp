import threading
import time
from dataclasses import dataclass

from flask import request

from . import cloud
from .config import settings
from .errors import PaasError

identityCacheSeconds = 60
agentTokenLifetimeSeconds = 6 * 3600


@dataclass(frozen=True)
class Session:
    token: str
    username: str
    tenant: str


knownTokens = {}
knownTokensLock = threading.Lock()


def sessionForToken(token):
    with knownTokensLock:
        cached = knownTokens.get(token)
    if cached and cached[0] > time.time():
        return cached[1]

    identity = cloud.whoAmI(token)
    if identity.get("role") != "consumer" or not identity.get("tenant"):
        raise PaasError(403, "log in with a tenant user")
    session = Session(token, identity["username"], identity["tenant"])

    with knownTokensLock:
        if len(knownTokens) > 1000:
            knownTokens.clear()
        knownTokens[token] = (time.time() + identityCacheSeconds, session)
    return session


def logIn(username, password):
    if not username or not password:
        raise PaasError(422, "username and password are needed")
    return sessionForToken(cloud.requestToken(username, password))


def requestSession():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise PaasError(401, "log in first: paas login")
    return sessionForToken(header[len("Bearer "):])


class AgentAccount:
    """The PaaS's own login in a tenant, for the loops that run when nobody is typing commands."""

    def __init__(self, username, password):
        self.username = username
        self.password = password
        self.session = None
        self.loggedInAt = 0
        self.lock = threading.Lock()

    def currentSession(self):
        with self.lock:
            if self.session is None or time.time() - self.loggedInAt > agentTokenLifetimeSeconds:
                self.session = logIn(self.username, self.password)
                self.loggedInAt = time.time()
            return self.session

    def forgetSession(self):
        with self.lock:
            self.session = None


agentAccounts = [AgentAccount(account["username"], account["password"]) for account in settings["agentAccounts"]]
