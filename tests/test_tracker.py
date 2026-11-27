import time
from uuid import uuid4

import httpx
import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from pisko import backend, agent_core
from pisko.agent_core import Activation, Queue, TOKEN_FILE, register_usb, validated_server

SECRET = pyotp.random_base32()
PASSWORD = str(uuid4())


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + str(tmp_path / "test.db"))
    monkeypatch.setattr(backend, "engine", engine)
    monkeypatch.setenv("PISKO_OWNER_HASH", backend.hasher.hash(PASSWORD))
    monkeypatch.setenv("PISKO_TOTP_SECRET", SECRET)
    monkeypatch.delenv("PISKO_REQUIRE_HTTPS", raising=False)
    backend.limits.clear()
    backend.Base.metadata.create_all(engine)
    with TestClient(backend.app, base_url="https://testserver") as test:
        yield test
    engine.dispose()


def login(client):
    response = client.post("/api/login", json={"password": PASSWORD, "code": pyotp.TOTP(SECRET).now()})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def enroll(client, owner):
    response = client.post("/api/enrollment", headers=owner)
    assert response.status_code == 200
    data = {"code": response.json()["code"], "name": "Synthetic QA device"}
    response = client.post("/api/enroll", json=data)
    assert response.status_code == 200, response.text
    assert client.post("/api/enroll", json=data).status_code == 401
    return response.json()["id"], {"Authorization": "Bearer " + response.json()["credential"]}


def position(**changes):
    return {"id": str(uuid4()), "kind": "position", "timestamp": time.time(), "status": "precise",
            "latitude": 0, "longitude": 0, "accuracy": 10, **changes}


def test_usb_insert_remove_repeat_unauthorized_and_revoked(tmp_path):
    trusted = tmp_path / "trusted"
    unknown = tmp_path / "unknown"
    trusted.mkdir()
    unknown.mkdir()
    key = register_usb(trusted, "a")
    monitor = Activation()
    assert monitor.scan({unknown: "b"}, [key]) == (set(), set())
    (unknown / TOKEN_FILE).write_bytes((trusted / TOKEN_FILE).read_bytes())
    assert monitor.scan({unknown: "b"}, [key]) == (set(), set())
    assert monitor.scan({trusted: "a"}, [key]) == ({key["id"]}, set())
    assert monitor.scan({trusted: "a"}, [key]) == (set(), set())
    assert monitor.scan({}, [key]) == (set(), {key["id"]})
    assert monitor.scan({trusted: "a"}, [key]) == ({key["id"]}, set())
    assert monitor.scan({trusted: "a"}, []) == (set(), {key["id"]})
    with pytest.raises(FileExistsError):
        register_usb(trusted, "a")
    assert register_usb(trusted, "a", reuse=True) == key


def test_restart_usb_state_round_trip(tmp_path):
    drive = tmp_path / "volume"
    drive.mkdir()
    registration = register_usb(drive, "a")
    assert Activation().scan({drive: "a"}, [registration])[0] == {registration["id"]}


@pytest.mark.parametrize("origin", ["http://example.org", "https://user@example.org", "https://example.org/path",
                                    "https://example.org:99999", "https://example.org?token=1"])
def test_unsafe_server(origin):
    with pytest.raises(ValueError):
        validated_server(origin)


def test_authentication_replay_and_logout(client):
    assert client.get("/api/devices").status_code == 401
    assert client.post("/api/login", json={"password": "invalid", "code": "123456"}).status_code == 401
    owner = login(client)
    assert client.post("/api/login", json={"password": PASSWORD, "code": pyotp.TOTP(SECRET).now()}).status_code == 401
    assert client.post("/api/logout", headers=owner).status_code == 200
    assert client.get("/api/devices", headers=owner).status_code == 401


def test_login_rate_limit(client):
    for _ in range(6):
        assert client.post("/api/login", json={"password": "invalid", "code": "123456"}).status_code == 401
    assert client.post("/api/login", json={"password": "invalid", "code": "123456"}).status_code == 429


def test_transport_limit(client, monkeypatch):
    monkeypatch.setenv("PISKO_REQUIRE_HTTPS", "1")
    assert client.get("http://testserver/api/devices").status_code == 400
    assert client.post("/api/login", content=b"x" * 9000).status_code == 413


def test_reports_replay_validation_and_revocation(client):
    owner = login(client)
    device_id, device = enroll(client, owner)
    assert client.get("/api/devices", headers=device).status_code == 401
    assert client.get("/api/device/status", headers=device).json() == {"authorized": True}
    assert client.get("/api/device/status", headers=owner).status_code == 401
    assert client.post("/api/reports", headers=owner, json=position()).status_code == 401
    body = position()
    assert client.post("/api/reports", headers=device, json=body).json() == {"duplicate": False}
    assert client.post("/api/reports", headers=device, json=body).json() == {"duplicate": True}
    assert client.post("/api/reports", headers=device, json={**body, "accuracy": 11}).status_code == 409
    assert client.post("/api/reports", headers=device, json=position(latitude=100)).status_code == 422
    assert client.post("/api/reports", headers=device, json=position(timestamp=time.time() + 200)).status_code == 422
    assert len(client.get("/api/history", headers=owner).json()) == 1
    assert client.delete("/api/devices/" + device_id, headers=owner).status_code == 200
    assert client.get("/api/device/status", headers=device).status_code == 401
    assert client.post("/api/reports", headers=device, json=position()).status_code == 401


@pytest.mark.parametrize("status", ["permission_denied", "unavailable"])
def test_unavailable_location(client, status):
    owner = login(client)
    _, device = enroll(client, owner)
    unavailable = position(status=status, latitude=None, longitude=None, accuracy=None)
    assert client.post("/api/reports", headers=device, json=unavailable).status_code == 200
    row = client.get("/api/devices", headers=owner).json()[0]
    assert row["fix"] is None
    assert row["status"] == "unavailable"
    assert row["latest"]["status"] == status


def test_geofence_stale_and_history_retention(client):
    owner = login(client)
    _, device = enroll(client, owner)
    assert client.post("/api/fences", headers=owner, json={"name": "Synthetic fence", "latitude": 0, "longitude": 0, "radius": 100}).status_code == 200
    old = position(timestamp=time.time() - 2 * backend.DAY, latitude=1)
    assert client.post("/api/reports", headers=device, json=old).status_code == 200
    assert client.get("/api/devices", headers=owner).json()[0]["status"] == "stale"
    for latitude in (1, 0, 1):
        assert client.post("/api/reports", headers=device, json=position(latitude=latitude)).status_code == 200
    events = client.get("/api/events", headers=owner).json()
    assert {"geofence_enter", "geofence_exit"} <= {row["kind"] for row in events}
    assert client.put("/api/settings", headers=owner, json={"retention_days": 1, "notifications": True}).status_code == 200
    assert client.post("/api/reports", headers=device, json=old).status_code == 410
    assert len(client.get("/api/history", headers=owner).json()) == 3


def test_ip_estimate_is_coarse_and_requires_https(monkeypatch):
    with pytest.raises(ValueError):
        agent_core.validated_ip_endpoint("http://tracker.example/ip")
    endpoint = agent_core.validated_ip_endpoint("https://tracker.example/ip")
    original = httpx.Client

    def lookup(request):
        assert str(request.url) == endpoint
        payload = {"latitude": 0, "longitude": 0, "accuracy_m": 100}
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(agent_core.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(lookup), **kw))
    assert agent_core.ip_estimate(endpoint) == {"status": "approximate", "source": "ip",
                                                "latitude": 0, "longitude": 0, "accuracy": 1000}


@pytest.mark.parametrize("native_status, expected_calls", [("permission_denied", 0), ("unavailable", 1)])
def test_worker_only_falls_back_for_unavailable_location(tmp_path, monkeypatch, native_status, expected_calls):
    import agent
    samples = []

    async def native_reading(saver):
        return {"status": native_status}

    def estimate(endpoint):
        samples.append(endpoint)
        return {"status": "approximate", "latitude": 0, "longitude": 0, "accuracy": 1000, "source": "ip"}

    monkeypatch.setattr(agent, "location", native_reading)
    monkeypatch.setattr(agent, "ip_estimate", estimate)
    queue = Queue(tmp_path / "worker.db")
    options = {"battery_saver": True, "interval": 900, "upload": False, "ip_endpoint": "https://local-fixture.example/ip"}
    agent.Work(options, queue, "unused", True, False).run()
    assert len(samples) == expected_calls
    _, reading = next(queue.batch())
    assert reading["status"] == ("approximate" if expected_calls else native_status)


def test_retry_schedule_caps_and_resets():
    schedule = agent_core.RetrySchedule()
    assert schedule.ready_at == 0
    for index, expected in enumerate((30, 60, 120, 240, 300, 300)):
        schedule.fail(1000 + index)
        assert schedule.ready_at == 1000 + index + expected
    schedule.reset()
    assert schedule.ready_at == 0 and schedule.failures == 0


def test_native_usb_notification_dispatch():
    import ctypes
    from ctypes import wintypes
    from agent import DeviceChange

    observed = []
    monitor = DeviceChange(lambda: observed.append(True))
    message = wintypes.MSG()
    message.message = 0x0219
    for event in (0x8000, 0x8004, 7, 0):
        message.wParam = event
        assert monitor.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(message)) == (False, 0)
    assert len(observed) == 3


def test_sync_retains_report_rejected_for_timestamp(tmp_path, monkeypatch):
    original = httpx.Client
    queue = Queue(tmp_path / "clock.db")
    queued = position()
    queue.add(queued)
    transport = httpx.MockTransport(lambda request: httpx.Response(
        422, json={"detail": "Report timestamp is in the future"}))
    monkeypatch.setattr(agent_core.httpx, "Client", lambda **kw: original(transport=transport, **kw))
    assert "pending data retained" in agent_core.sync(queue, "https://tracker.example", "token", lambda: False)
    assert next(queue.batch())[1] == queued


def test_dpapi_offline_reconnect(tmp_path, monkeypatch):
    original = httpx.Client
    queue = Queue(tmp_path / "queue.db")
    body = position()
    queue.add(body)
    assert str(body["id"]).encode() not in queue.path.read_bytes()

    def offline(request):
        raise httpx.ConnectError("Synthetic disconnect", request=request)

    monkeypatch.setattr(agent_core.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(offline), **kw))
    assert agent_core.sync(queue, "https://tracker.example", "token", lambda: False).startswith("Offline")
    assert queue.pending()

    def online(request):
        assert request.headers["Authorization"] == "Bearer token"
        return httpx.Response(200, json={"duplicate": False})

    monkeypatch.setattr(agent_core.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(online), **kw))
    assert agent_core.sync(queue, "https://tracker.example", "token", lambda: False) == "Connected"
    assert not queue.pending()
