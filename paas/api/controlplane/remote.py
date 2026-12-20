import json

import requests

from .errors import PaasError

passedThroughCodes = (401, 403, 404, 409, 422)


def detailOf(response):
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if detail is None:
        return f"HTTP {response.status_code} {response.text[:200]}"
    return detail if isinstance(detail, str) else json.dumps(detail)


def callService(serviceName, baseUrl, method, path, token=None, body=None, form=None, timeout=60, allowNotFound=False):
    headers = {"Authorization": "Bearer " + token} if token else {}
    try:
        response = requests.request(method, baseUrl + path, headers=headers, json=body, data=form, timeout=timeout)
    except requests.RequestException as error:
        raise PaasError(502, f"{serviceName} does not answer ({error.__class__.__name__})")

    if allowNotFound and response.status_code == 404:
        return None
    if response.status_code >= 400:
        statusCode = response.status_code if response.status_code in passedThroughCodes else 502
        raise PaasError(statusCode, f"{serviceName}: {detailOf(response)}")

    if not response.content:
        return None
    return response.json()
