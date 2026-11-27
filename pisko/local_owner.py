"""DPAPI-backed owner enrollment for the explicit Windows loopback mode."""
import base64
import json
from uuid import uuid4


def wrap(password_hash, totp_secret):
    from pisko.agent_core import dpapi

    payload = json.dumps({"password_hash": password_hash, "totp_secret": totp_secret}).encode()
    return {"generation": uuid4().hex, "sealed": base64.b64encode(dpapi(payload)).decode("ascii")}


def unwrap(record):
    from pisko.agent_core import dpapi

    value = json.loads(dpapi(base64.b64decode(record["sealed"], validate=True), decrypt=True))
    return value["password_hash"], value["totp_secret"], record["generation"]
