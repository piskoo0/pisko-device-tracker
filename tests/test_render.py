import json
from pathlib import Path
from uuid import uuid4

import pyotp
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from deploy.render_start import configure
from pisko import backend


def test_render_bootstrap_normalizes_postgres_and_fails_closed():
    auth = {"PISKO_OWNER_HASH": PasswordHasher().hash(uuid4().hex), "PISKO_TOTP_SECRET": pyotp.random_base32()}
    environment = {**auth, "PISKO_RENDER_DATABASE_URL": "postgresql://owner@dpg-fixture/db?sslmode=disable",
                   "PISKO_DEV": "1", "PISKO_LOCAL_OWNER": "1", "PORT": "10004"}
    assert configure(environment) == 10004
    database = make_url(environment["PISKO_DATABASE_URL"])
    assert database.drivername == "postgresql+psycopg"
    assert database.query["sslmode"] == "require"
    assert environment["PISKO_REQUIRE_HTTPS"] == environment["PISKO_REPORTING_GATE"] == "1"
    assert "PISKO_DEV" not in environment and "PISKO_LOCAL_OWNER" not in environment
    for url in ("sqlite:///local.db", "postgresql://owner@dpg-fixture.example.org/db"):
        with pytest.raises(ValueError):
            configure({**auth, "PISKO_RENDER_DATABASE_URL": url})


def test_render_blueprint_explicitly_keeps_device_reporting_disabled():
    blueprint = json.loads((Path(__file__).resolve().parents[1] / "render.yaml").read_text())
    service, = blueprint["services"]
    database, = blueprint["databases"]
    env = {item["key"]: item for item in service["envVars"]}
    assert service["autoDeployTrigger"] == "off" and service["plan"] == database["plan"] == "free"
    assert database["ipAllowList"] == []
    assert env["PISKO_EXTERNAL_REPORTING"]["value"] == "0"
    for secret in ("PISKO_OWNER_HASH", "PISKO_TOTP_SECRET"):
        assert env[secret] == {"key": secret, "sync": False}


def test_render_health_reporting_gate_and_owner_totp(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + str(tmp_path / "render-test.db"))
    backend.Base.metadata.create_all(engine)
    monkeypatch.setattr(backend, "engine", engine)
    monkeypatch.setenv("PISKO_REPORTING_GATE", "1")
    monkeypatch.setenv("PISKO_REQUIRE_HTTPS", "1")
    monkeypatch.delenv("PISKO_DEV", raising=False)
    monkeypatch.delenv("PISKO_EXTERNAL_REPORTING", raising=False)
    password, seed = uuid4().hex, pyotp.random_base32()
    monkeypatch.setenv("PISKO_OWNER_HASH", backend.hasher.hash(password))
    monkeypatch.setenv("PISKO_TOTP_SECRET", seed)
    backend.limits.clear()
    with TestClient(backend.app, base_url="https://testserver") as client:
        assert client.get("http://testserver/healthz").status_code == 200
        assert client.get("http://testserver/api/devices").status_code == 400
        assert client.get("/api/devices").status_code == 401
        for route in ("enrollment", "enroll", "reports"):
            assert client.post("/api/" + route).status_code == 503
        assert client.get("/api/device/status").status_code == 503
        assert client.post("/api/login", json={"password": password, "code": "abcdef"}).status_code == 422
        sign_in = client.post("/api/login", json={"password": password, "code": pyotp.TOTP(seed).now()})
        assert sign_in.status_code == 200
        headers = {"Authorization": "Bearer " + sign_in.json()["token"]}
        assert client.get("/api/devices", headers=headers).json() == []
        monkeypatch.setenv("PISKO_EXTERNAL_REPORTING", "1")
        assert client.post("/api/reports").status_code == 401
    engine.dispose()
