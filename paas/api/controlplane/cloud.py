from .config import settings
from .remote import callService


def callCloud(method, path, token=None, **options):
    return callService("cloud API", settings["cloudApi"], method, path, token, **options)


def requestToken(username, password):
    answer = callCloud("POST", "/auth/token", form={"username": username, "password": password})
    return answer["access_token"]


def whoAmI(token):
    return callCloud("GET", "/auth/me", token)


def listPorts(token):
    return callCloud("GET", "/tenant/ports", token)


def findPort(token, campusPort):
    return next((port for port in listPorts(token) if port["campus_port"] == campusPort), None)


def openPort(token, target, port, campusPort=None):
    body = {"target": target, "port": port}
    if campusPort:
        body["campus_port"] = campusPort
    return callCloud("POST", "/tenant/ports", token, body=body)


def closePort(token, campusPort):
    callCloud("DELETE", f"/tenant/ports/{campusPort}", token, allowNotFound=True)


def holdAddress(token, address, note):
    # an extra address of the tenant's subnet: the hub gives it to no new VM and no DHCP lease
    return callCloud("POST", "/tenant/ips", token, body={"ip": address, "note": note})
