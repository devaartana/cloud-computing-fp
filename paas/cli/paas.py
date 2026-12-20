#!/usr/bin/env python3
"""paas - the command line of the PaaS.

    paas login --url http://<lab-pc>:<port>       log in with your tenant user
    paas deploy shop nginx:alpine --port 80         create an app, or roll out a new image
    paas scale shop 3 | paas logs shop | paas env shop KEY=VALUE | paas delete shop | paas list
    paas db create shopdb ; paas db attach shopdb shop

In a pipeline, PAAS_URL, VDC_USER and VDC_PASS in the environment log in without asking.
Every change prints its progress and exits with 1 if it failed.
"""
import argparse
import getpass
import json
import os
import sys
import time

import requests

configPath = os.path.expanduser(os.environ.get("PAAS_CLI_CONFIG", "~/.paas/config.json"))
operationTimeoutSeconds = 1800
connectionAttempts = 4


class CliError(Exception):
    pass


# ---------------------------------------------------------------- talking to the PaaS
def loadConfig():
    try:
        with open(configPath) as configFile:
            return json.load(configFile)
    except (FileNotFoundError, ValueError):
        return {}


def saveConfig(config):
    os.makedirs(os.path.dirname(configPath), mode=0o700, exist_ok=True)
    with open(configPath, "w") as configFile:
        json.dump(config, configFile, indent=2)
    os.chmod(configPath, 0o600)


def detailOf(response):
    try:
        return response.json().get("detail") or response.text
    except ValueError:
        return f"HTTP {response.status_code} {response.text[:200]}"


class Client:
    def __init__(self):
        self.config = loadConfig()
        self.baseUrl = (os.environ.get("PAAS_URL") or self.config.get("url") or "").rstrip("/")
        self.token = self.config.get("token") if self.config.get("url") == self.baseUrl else None

    def logIn(self, username, password):
        answer = self.send("POST", "/api/login", {"username": username, "password": password}, authenticated=False)
        self.token = answer["token"]
        self.config.update(url=self.baseUrl, token=self.token, username=answer["username"], tenant=answer["tenant"])
        saveConfig(self.config)
        return answer

    def logInFromEnvironment(self):
        username = os.environ.get("VDC_USER")
        password = os.environ.get("VDC_PASS")
        if not username or not password:
            return False
        self.logIn(username, password)
        return True

    def request(self, method, path, body, authenticated):
        # Every change converges, so sending it again after a dropped connection is safe.
        headers = {"Authorization": "Bearer " + self.token} if authenticated and self.token else {}
        for attempt in range(connectionAttempts):
            try:
                return requests.request(method, self.baseUrl + path, json=body, headers=headers, timeout=180)
            except requests.RequestException as error:
                if attempt == connectionAttempts - 1:
                    raise CliError(f"the PaaS at {self.baseUrl} does not answer ({error.__class__.__name__})")
                time.sleep(3)

    def send(self, method, path, body=None, authenticated=True, raw=False):
        if not self.baseUrl:
            raise CliError("no PaaS URL: run paas login --url http://<lab-pc>:<port> (or set PAAS_URL)")
        if authenticated and not self.token and not self.logInFromEnvironment():
            raise CliError("not logged in: run paas login")

        response = self.request(method, path, body, authenticated)
        if response.status_code == 401 and authenticated and self.logInFromEnvironment():
            response = self.request(method, path, body, authenticated)

        if response.status_code == 401 and authenticated:
            raise CliError("your login has expired: run paas login")
        if response.status_code >= 400:
            raise CliError(detailOf(response))
        return response.text if raw else response.json()

    def follow(self, answer, wait=True):
        operation = answer["operation"]
        if not wait:
            print(f"started {operation['kind']} of {operation['project']}: paas operation {operation['id']}")
            return operation

        shownLines = 0
        deadline = time.time() + operationTimeoutSeconds
        while True:
            for line in operation["log"][shownLines:]:
                print(line, flush=True)
            shownLines = len(operation["log"])
            if operation["status"] != "running":
                break
            if time.time() > deadline:
                raise CliError(f"still running after {operationTimeoutSeconds} s: paas operation {operation['id']}")
            time.sleep(2)
            operation = self.send("GET", f"/api/operations/{operation['id']}")

        if operation["status"] == "failed":
            raise CliError(operation["error"])
        return operation


# ---------------------------------------------------------------- output
def printTable(rows, columns):
    if not rows:
        print("(none)")
        return

    cells = [[str(row.get(key) if row.get(key) is not None else "-") for key, _ in columns] for row in rows]
    widths = [max(len(title), *(len(line[index]) for line in cells)) for index, (_, title) in enumerate(columns)]
    print("  ".join(title.ljust(width) for (_, title), width in zip(columns, widths)).rstrip())
    for line in cells:
        print("  ".join(value.ljust(width) for value, width in zip(line, widths)).rstrip())


def printResult(operation):
    result = operation.get("result") or {}
    summary = "changed" if operation["changed"] else "unchanged"

    details = []
    if result.get("release"):
        details.append(f"release {result['release']}")
    if result.get("replicas"):
        details.append(f"{result['replicas']} replica(s)")
    if result.get("url"):
        details.append(result["url"])

    print(f"{operation['project']}: {summary}" + (" - " + ", ".join(details) if details else ""))


def parseAssignments(assignments):
    values = {}
    for assignment in assignments:
        key, separator, value = assignment.partition("=")
        if not separator or not key:
            raise CliError(f"{assignment}: write KEY=VALUE")
        values[key] = value
    return values


# ---------------------------------------------------------------- commands
def commandLogin(client, arguments):
    if arguments.url:
        client.baseUrl = arguments.url.rstrip("/")

    username = arguments.username or os.environ.get("VDC_USER") or input("tenant user: ")
    password = os.environ.get("VDC_PASS") or getpass.getpass(f"password for {username}: ")

    answer = client.logIn(username, password)
    print(f"logged in as {answer['username']} (tenant {answer['tenant']}) at {client.baseUrl}")


def commandLogout(client, arguments):
    client.config.pop("token", None)
    saveConfig(client.config)
    print("logged out")


def commandWhoami(client, arguments):
    answer = client.send("GET", "/api/whoami")
    print(f"{answer['username']} (tenant {answer['tenant']}) at {client.baseUrl}")


def commandList(client, arguments):
    printTable(client.send("GET", "/api/projects"),
               [("name", "NAME"), ("kind", "KIND"), ("status", "STATUS"), ("image", "IMAGE"), ("url", "URL")])


def commandDeploy(client, arguments):
    body = {"image": arguments.image}
    optional = {"port": arguments.port, "replicas": arguments.replicas, "memoryMb": arguments.memory,
                "cpus": arguments.cpus, "healthPath": arguments.healthPath, "campusPort": arguments.campusPort}
    body.update({key: value for key, value in optional.items() if value})
    if arguments.env:
        body["env"] = parseAssignments(arguments.env)

    operation = client.follow(client.send("POST", f"/api/apps/{arguments.app}/deploy", body), not arguments.noWait)
    if not arguments.noWait:
        printResult(operation)


def commandScale(client, arguments):
    answer = client.send("POST", f"/api/apps/{arguments.app}/scale", {"replicas": arguments.replicas})
    operation = client.follow(answer, not arguments.noWait)
    if not arguments.noWait:
        printResult(operation)


def commandLogs(client, arguments):
    query = f"?tail={arguments.tail}" + ("&router=true" if arguments.router else "")
    for line in client.send("GET", f"/api/apps/{arguments.app}/logs{query}")["lines"]:
        print(line)


def commandEnv(client, arguments):
    if not arguments.assignments and not arguments.unset:
        env = client.send("GET", f"/api/apps/{arguments.app}/env")["env"]
        for key in sorted(env):
            print(f"{key}={env[key]}")
        return

    body = {"set": parseAssignments(arguments.assignments), "unset": arguments.unset or []}
    printResult(client.follow(client.send("PATCH", f"/api/apps/{arguments.app}/env", body)))


def commandDelete(client, arguments):
    if not arguments.yes and sys.stdin.isatty():
        if input(f"delete {arguments.app} and all its replicas? (yes/no) ").strip() != "yes":
            print("nothing deleted")
            return

    client.follow(client.send("DELETE", f"/api/apps/{arguments.app}"))
    print(f"{arguments.app}: deleted")


def commandInfo(client, arguments):
    info = client.send("GET", f"/api/apps/{arguments.app}")
    if arguments.json:
        print(json.dumps(info, indent=2))
        return

    autoscale = info["autoscale"]
    print(f"app       {info['name']}")
    print(f"url       {info['url'] or '-'}")
    print(f"image     {info['image']} (release {info['release']}, previous {info['previousImage'] or '-'})")
    print(f"port      {info['port']}   memory {info['memoryMb']} MB   cpus {info['cpus']}   health {info['healthPath']}")
    print(f"database  {info['database'] or '-'}")
    print(f"autoscale {autoscale['min']}-{autoscale['max']} replicas at {autoscale['rps']} req/s each" if autoscale else "autoscale off")
    print()

    rows = info["replicas"] + ([dict(info["router"], role="router")] if info["router"] else [])
    for row in rows:
        row.setdefault("role", "replica")
    printTable(rows, [("name", "CONTAINER"), ("role", "ROLE"), ("host", "HOST"), ("endpoint", "ENDPOINT"),
                      ("release", "RELEASE"), ("status", "STATUS"), ("state", "STATE")])


def commandRollback(client, arguments):
    printResult(client.follow(client.send("POST", f"/api/apps/{arguments.app}/rollback")))


def commandAutoscale(client, arguments):
    if arguments.off:
        answer = client.send("DELETE", f"/api/apps/{arguments.app}/autoscale")
    else:
        if arguments.min is None or arguments.max is None or arguments.rps is None:
            raise CliError("give --min, --max and --rps, or --off")
        answer = client.send("PUT", f"/api/apps/{arguments.app}/autoscale",
                             {"min": arguments.min, "max": arguments.max, "rps": arguments.rps})
    printResult(client.follow(answer))


def commandMetrics(client, arguments):
    print(client.send("GET", f"/api/apps/{arguments.app}/metrics", raw=True), end="")


def commandHosts(client, arguments):
    rows = []
    for host in client.send("GET", "/api/hosts"):
        names = [f"{item['name']} ({item['project'] or '-'})" for item in host["containers"]]
        rows.append(dict(host, containers=", ".join(names) or "-"))

    printTable(rows, [("name", "HOST"), ("status", "STATUS"), ("memoryMb", "MEMORY MB"), ("freeMb", "FREE MB"),
                      ("containers", "CONTAINERS (PROJECT)")])


def commandEvents(client, arguments):
    query = f"?limit={arguments.limit}" + (f"&project={arguments.project}" if arguments.project else "")
    for event in client.send("GET", f"/api/events{query}"):
        print(f"{event['time']}  {event['project']:<20}  {event['message']}")


def commandOperation(client, arguments):
    operation = client.send("GET", f"/api/operations/{arguments.id}")
    client.follow({"operation": operation})
    printResult(operation if operation["status"] != "running" else client.send("GET", f"/api/operations/{arguments.id}"))


def commandDbCreate(client, arguments):
    body = {"version": arguments.version} if arguments.version else {}
    printResult(client.follow(client.send("POST", f"/api/databases/{arguments.name}", body)))


def commandDbInfo(client, arguments):
    info = client.send("GET", f"/api/databases/{arguments.name}")
    if arguments.json:
        print(json.dumps(info, indent=2))
        return

    print(f"database  {info['name']} ({info['image']}, {info['status']})")
    print(f"host      {info.get('host', '-')}:{info.get('port', '-')}  (reachable from the apps of the tenant)")
    print(f"user      {info.get('user', '-')}   database {info.get('database', '-')}")
    print(f"url       {info.get('url', '-')}")
    print(f"apps      {', '.join(info['attachedApps']) or '-'}")
    print(f"backup    {info.get('newestDump') or '- (no dump yet)'}")


def commandDbDelete(client, arguments):
    if not arguments.yes and sys.stdin.isatty():
        if input(f"delete database {arguments.name} and its data? (yes/no) ").strip() != "yes":
            print("nothing deleted")
            return

    client.follow(client.send("DELETE", f"/api/databases/{arguments.name}"))
    print(f"{arguments.name}: deleted")


def commandDbAttach(client, arguments):
    answer = client.send("POST", f"/api/databases/{arguments.name}/attach", {"app": arguments.app})
    printResult(client.follow(answer))


# ---------------------------------------------------------------- arguments
def buildParser():
    parser = argparse.ArgumentParser(prog="paas", description="deploy and run apps on the PaaS")
    commands = parser.add_subparsers(dest="command", required=True)

    login = commands.add_parser("login", help="log in with your tenant user")
    login.add_argument("--url", help="the PaaS, e.g. http://<lab-pc>:<port>")
    login.add_argument("--username", "-u")
    login.set_defaults(handler=commandLogin)

    commands.add_parser("logout", help="forget the login").set_defaults(handler=commandLogout)
    commands.add_parser("whoami", help="who am I logged in as").set_defaults(handler=commandWhoami)
    commands.add_parser("list", help="my apps and databases").set_defaults(handler=commandList)

    deploy = commands.add_parser("deploy", help="create an app or roll out a change (does nothing if it already matches)")
    deploy.add_argument("app")
    deploy.add_argument("image", help="a public image, e.g. nginx:alpine or ghcr.io/org/app:<sha>")
    deploy.add_argument("--port", type=int, help="the port the app listens on in its container (default 80)")
    deploy.add_argument("--replicas", type=int, help="how many replicas (default: as now, or 1)")
    deploy.add_argument("--env", action="append", metavar="KEY=VALUE", help="set an env var (repeat for more)")
    deploy.add_argument("--memory", type=int, help="MB per replica (default 256)")
    deploy.add_argument("--cpus", type=float, help="CPUs per replica (default 0.5)")
    deploy.add_argument("--health-path", dest="healthPath", help="path that answers when the app is up (default /)")
    deploy.add_argument("--campus-port", dest="campusPort", type=int,
                        help="the port of the app's URL on <lab-pc>, e.g. 47002 (default: the next free one); kept for the app's life")
    deploy.add_argument("--no-wait", dest="noWait", action="store_true", help="start it and return at once")
    deploy.set_defaults(handler=commandDeploy)

    scale = commands.add_parser("scale", help="set the number of replicas")
    scale.add_argument("app")
    scale.add_argument("replicas", type=int)
    scale.add_argument("--no-wait", dest="noWait", action="store_true")
    scale.set_defaults(handler=commandScale)

    logs = commands.add_parser("logs", help="the output of every replica, merged by time")
    logs.add_argument("app")
    logs.add_argument("--tail", type=int, default=100)
    logs.add_argument("--router", action="store_true", help="include the router's log")
    logs.set_defaults(handler=commandLogs)

    env = commands.add_parser("env", help="show the env vars, or change them (a rolling update)")
    env.add_argument("app")
    env.add_argument("assignments", nargs="*", metavar="KEY=VALUE")
    env.add_argument("--unset", action="append", metavar="KEY")
    env.set_defaults(handler=commandEnv)

    delete = commands.add_parser("delete", help="delete an app, its replicas, router and URL")
    delete.add_argument("app")
    delete.add_argument("--yes", action="store_true", help="do not ask")
    delete.set_defaults(handler=commandDelete)

    info = commands.add_parser("info", help="an app: URL, release, replicas and their hosts")
    info.add_argument("app")
    info.add_argument("--json", action="store_true")
    info.set_defaults(handler=commandInfo)

    rollback = commands.add_parser("rollback", help="deploy the previous image again")
    rollback.add_argument("app")
    rollback.set_defaults(handler=commandRollback)

    autoscale = commands.add_parser("autoscale", help="scale by request rate")
    autoscale.add_argument("app")
    autoscale.add_argument("--min", type=int)
    autoscale.add_argument("--max", type=int)
    autoscale.add_argument("--rps", type=float, help="requests per second one replica should take")
    autoscale.add_argument("--off", action="store_true")
    autoscale.set_defaults(handler=commandAutoscale)

    metrics = commands.add_parser("metrics", help="CSV of request rate, replicas and hosts over time (autoscaled apps)")
    metrics.add_argument("app")
    metrics.set_defaults(handler=commandMetrics)

    commands.add_parser("hosts", help="the container hosts and what runs on them").set_defaults(handler=commandHosts)

    events = commands.add_parser("events", help="what the PaaS did, newest last (scaling, failover, ...)")
    events.add_argument("--project")
    events.add_argument("--limit", type=int, default=50)
    events.set_defaults(handler=commandEvents)

    operation = commands.add_parser("operation", help="follow an operation started with --no-wait")
    operation.add_argument("id")
    operation.set_defaults(handler=commandOperation)

    database = commands.add_parser("db", help="managed PostgreSQL")
    databaseCommands = database.add_subparsers(dest="databaseCommand", required=True)

    create = databaseCommands.add_parser("create", help="create a database (does nothing if it exists)")
    create.add_argument("name")
    create.add_argument("--version", help="PostgreSQL major version (default 16)")
    create.set_defaults(handler=commandDbCreate)

    databaseInfo = databaseCommands.add_parser("info", help="connection details")
    databaseInfo.add_argument("name")
    databaseInfo.add_argument("--json", action="store_true")
    databaseInfo.set_defaults(handler=commandDbInfo)

    databaseDelete = databaseCommands.add_parser("delete", help="delete a database and its data")
    databaseDelete.add_argument("name")
    databaseDelete.add_argument("--yes", action="store_true")
    databaseDelete.set_defaults(handler=commandDbDelete)

    attach = databaseCommands.add_parser("attach", help="give an app the database's DATABASE_URL")
    attach.add_argument("name", help="the database")
    attach.add_argument("app")
    attach.set_defaults(handler=commandDbAttach)

    return parser


def main():
    arguments = buildParser().parse_args()
    try:
        arguments.handler(Client(), arguments)
    except CliError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
