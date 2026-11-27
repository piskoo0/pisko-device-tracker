import os

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

from pisko import backend
from pisko.local_owner import wrap


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI enrollment")
def test_owner_setup_reset_and_device_preservation(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + str(tmp_path / "owner.db"))
    backend.Base.metadata.create_all(engine)
    monkeypatch.setattr(backend, "engine", engine)
    monkeypatch.setenv("PISKO_LOCAL_OWNER", "1")
    for name in ("PISKO_DEV", "PISKO_OWNER_HASH", "PISKO_TOTP_SECRET", "PISKO_REQUIRE_HTTPS"):
        monkeypatch.delenv(name, raising=False)
    backend.limits.clear()
    first = "synthetic passphrase before reset"
    second = "synthetic passphrase after reset"

    def configure(password):
        seed = pyotp.random_base32()
        with Session(engine) as db:
            db.merge(backend.Config(key="local_owner", data=wrap(backend.hasher.hash(password), seed)))
            db.execute(delete(backend.Secret).where(backend.Secret.purpose.in_(["session", "otp", "enroll"])))
            db.commit()
        return pyotp.TOTP(seed)

    def sign_in(client, password, authenticator):
        return client.post("/api/login", json={"password": password, "code": authenticator.now()})

    with Session(engine) as db:
        db.add(backend.Device(id="fixture", digest="fixture", name="Preserved test device"))
        db.commit()
    with TestClient(backend.app, client=("127.0.0.1", 10200)) as client:
        assert client.post("/api/login", json={"password": first, "code": "123456"}).status_code == 503
        first_otp = configure(first)
        old = sign_in(client, first, first_otp)
        assert old.status_code == 200
        old_headers = {"Authorization": "Bearer " + old.json()["token"]}
        second_otp = configure(second)
        assert client.get("/api/devices", headers=old_headers).status_code == 401
        assert sign_in(client, first, second_otp).status_code == 401
        new = sign_in(client, second, second_otp)
        assert new.status_code == 200
        headers = {"Authorization": "Bearer " + new.json()["token"]}
        assert client.get("/api/devices", headers=headers).json()[0]["id"] == "fixture"
    with TestClient(backend.app, base_url="https://testserver", client=("192.0.2.10", 10200)) as remote:
        assert sign_in(remote, second, second_otp).status_code == 403
    engine.dispose()
