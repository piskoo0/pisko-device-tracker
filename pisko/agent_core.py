import asyncio
import ctypes
import hashlib
import hmac
import json
import math
import os
import platform
import secrets
import sqlite3
import time
from ctypes import wintypes
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psutil

class RetrySchedule:
    def __init__(self):
        self.reset()

    def reset(self):
        self.failures = 0
        self.ready_at = 0.0

    def fail(self, now):
        self.failures = min(self.failures + 1, 5)
        self.ready_at = now + min(300, 30 * 2 ** (self.failures - 1))


TOKEN_FILE = "PISKO-Device-Tracker.key"
ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PISKO Device Tracker"
DEFAULTS = {
    "server": "http://127.0.0.1:8765",
    "device": "",
    "interval": 300,
    "ip_endpoint": "",
    "battery_saver": True,
    "usb_mode": True,
    "notifications": False,
    "enabled": False,
    "active": False,
    "paused": False,
    "usb": [],
}


def validated_server(value):
    value = value.strip().rstrip("/")
    parts = urlsplit(value)
    _ = parts.port
    if not parts.hostname or parts.path or parts.query or parts.fragment or parts.username is not None:
        raise ValueError("Enter a server origin without a path or credentials")
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in {"127.0.0.1", "::1"}):
        raise ValueError("The server must use HTTPS, except on loopback")
    return value


def windows_kernel():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def volumes():
    kernel = windows_kernel()
    mask = kernel.GetLogicalDrives()
    result = {}
    for index in range(26):
        if not mask & (1 << index):
            continue
        root = chr(65 + index) + ":\\"
        path = ctypes.c_wchar_p(root)
        if kernel.GetDriveTypeW(path) != 2:  # DRIVE_REMOVABLE
            continue
        serial = wintypes.DWORD()
        if kernel.GetVolumeInformationW(path, None, 0, ctypes.byref(serial), None, None, None, 0):
            result[root] = f"{serial.value:08x}"
    return result


def register_usb(root, serial, reuse=False):
    path = Path(root) / TOKEN_FILE
    if reuse:
        with path.open("r", encoding="ascii") as handle:
            value = handle.read(65)
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError("The existing USB key is invalid.")
    else:
        value = secrets.token_hex(32)
        with path.open("x", encoding="ascii") as handle:
            handle.write(value)
    digest = hashlib.sha256(value.encode()).hexdigest()
    return {"id": digest[:12], "digest": digest, "serial": serial, "label": root}


def match_usb(root, serial, devices):
    if not any(entry["serial"] == serial for entry in devices):
        return None
    try:
        with (Path(root) / TOKEN_FILE).open("rb") as handle:
            value = handle.read(65)
        if len(value) != 64:
            return None
        digest = hashlib.sha256(value).hexdigest()
    except OSError:
        return None
    return next((entry["id"] for entry in devices
                 if entry["serial"] == serial and hmac.compare_digest(entry["digest"], digest)), None)


class Activation:
    def __init__(self):
        self.present = {}

    def scan(self, attached, devices):
        current = {root: key for root, serial in attached.items()
                   if (key := match_usb(root, serial, devices))}
        inserted = set(current.values()) - set(self.present.values())
        removed = set(self.present.values()) - set(current.values())
        self.present = current
        return inserted, removed


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def dpapi(data, decrypt=False):
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    source = ctypes.create_string_buffer(data)
    incoming = Blob(len(data), ctypes.cast(source, ctypes.c_void_p))
    outgoing = Blob()
    if decrypt:
        result = crypt.CryptUnprotectData(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing))
    else:
        result = crypt.CryptProtectData(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing))
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        windows_kernel().LocalFree(ctypes.c_void_p(outgoing.data))


class Queue:
    def __init__(self, path):
        self.path = path
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS queue (seq INTEGER PRIMARY KEY, blob BLOB NOT NULL)")

    def add(self, report):
        blob = dpapi(json.dumps(report).encode())
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO queue (blob) VALUES (?)", (blob,))
            db.execute("DELETE FROM queue WHERE seq <= (SELECT max(seq) - 5000 FROM queue)")

    def pending(self):
        with sqlite3.connect(self.path) as db:
            return db.execute('SELECT 1 FROM queue LIMIT 1').fetchone() is not None

    def batch(self):
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT seq, blob FROM queue ORDER BY seq LIMIT 40").fetchall()
        for seq, blob in rows:
            yield seq, json.loads(dpapi(blob, decrypt=True))

    def remove(self, seq):
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM queue WHERE seq = ?", (seq,))

    def clear(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM queue")


def report(kind, interval, **data):
    battery = psutil.sensors_battery()
    return {"kind": kind, "interval": interval, "id": str(uuid4()),
            "timestamp": time.time(), "battery": battery.percent if battery else None,
            "os": platform.platform()[:100], **data}


async def location(saver):
    from winrt.windows.devices.geolocation import Geolocator, PositionAccuracy, PositionStatus
    sensor = Geolocator()
    sensor.desired_accuracy = PositionAccuracy.DEFAULT if saver else PositionAccuracy.HIGH
    try:
        result = await asyncio.wait_for(sensor.get_geoposition_async(), timeout=25)
    except OSError as error:
        denied = getattr(error, "winerror", None) in {5, -2147024891, 2147942405}
        return {"status": "permission_denied" if denied or sensor.location_status == PositionStatus.DISABLED else "unavailable"}
    except TimeoutError:
        return {"status": "permission_denied" if sensor.location_status == PositionStatus.DISABLED else "unavailable"}
    coordinate = result.coordinate
    point = coordinate.point.position
    accuracy = max(1, coordinate.accuracy)
    return {"status": "precise" if accuracy <= 100 else "approximate",
            "latitude": point.latitude, "longitude": point.longitude,
            "accuracy": accuracy, "timestamp": coordinate.timestamp.timestamp(), "source": "windows"}


def validated_ip_endpoint(value):
    value = value.strip()
    if value:
        parts = urlsplit(value)
        _ = parts.port
        if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.fragment:
            raise ValueError("IP fallback requires an HTTPS endpoint without embedded credentials.")
    return value


def ip_estimate(endpoint):
    try:
        with httpx.Client(timeout=4, trust_env=False) as client:
            response = client.get(endpoint)
            response.raise_for_status()
        data = response.json()
        latitude, longitude = float(data["latitude"]), float(data["longitude"])
        accuracy = float(data["accuracy_m"])
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180 or not math.isfinite(accuracy) or not 0 < accuracy <= 40000000:
            return None
        return {"status": "approximate", "source": "ip", "latitude": latitude,
                "longitude": longitude, "accuracy": max(1000, accuracy)}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def authorization_revoked(server, credential):
    try:
        with httpx.Client(timeout=4, trust_env=False) as client:
            response = client.get(server + "/api/device/status", headers={"Authorization": "Bearer " + credential})
            if response.status_code in {401, 403}:
                return True
            # A 1.0 backend has no status endpoint and still checks report credentials.
            return False if response.status_code in {200, 404} else None
    except httpx.RequestError:
        return None


def sync(queue, server, credential, cancelled):
    with httpx.Client(timeout=6, trust_env=False) as client:
        for seq, item in queue.batch():
            if cancelled():
                return "Paused"
            try:
                response = client.post(server + "/api/reports", json=item, headers={"Authorization": "Bearer " + credential})
            except httpx.RequestError:
                return "Offline · reports queued"
            if response.status_code in {401, 403}:
                return "Device authorization revoked or invalid"
            if response.status_code == 429:
                return "Online · server rate limit"
            if response.status_code == 422:
                return "Report validation failed · pending data retained; check Windows date and time"
            if response.status_code not in {200, 410}:
                return f"Online · server rejected report ({response.status_code})"
            queue.remove(seq)
    return "Connected"
