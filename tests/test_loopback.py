import socket
import threading
import time
from uuid import uuid4

import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from pisko import agent_core, backend


def test_offline_queue_then_real_loopback_and_revocation(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + str(tmp_path / "live.db"))
    backend.Base.metadata.create_all(engine)
    monkeypatch.setattr(backend, "engine", engine)
    monkeypatch.delenv("PISKO_REQUIRE_HTTPS", raising=False)
    monkeypatch.delenv("PISKO_DEV", raising=False)
    backend.limits.clear()
    credential = "loopback-synthetic-credential-" + uuid4().hex
    with Session(engine) as db:
        db.add(backend.Device(id="qa", digest=backend.digest(credential), name="Loopback QA"))
        db.commit()
    queue = agent_core.Queue(tmp_path / "outbox.db")
    queued = {"kind": "position", "status": "unavailable", "timestamp": time.time(), "id": str(uuid4())}
    queue.add(queued)

    with socket.socket() as transport:
        transport.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{transport.getsockname()[1]}"
        assert agent_core.sync(queue, origin, credential, lambda: False).startswith("Offline")
        assert queue.pending()
        transport.listen()
        server = uvicorn.Server(uvicorn.Config(backend.app, log_level="warning", ws="none"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [transport]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started
            assert agent_core.authorization_revoked(origin, credential) is False
            assert agent_core.sync(queue, origin, credential, lambda: False) == "Connected"
            assert not queue.pending()
            with Session(engine) as db:
                assert db.get(backend.Report, ("qa", queued["id"])) is not None
                device = db.get(backend.Device, "qa")
                device.revoked = True
                db.commit()
            assert agent_core.authorization_revoked(origin, credential) is True
            from agent import Work
            results = []
            task = Work({"server": origin, "upload": True}, queue, credential, True, True)
            task.result.connect(results.append)
            task.run()
            assert results == ["Device authorization revoked or invalid"]
            assert not queue.pending()
        finally:
            server.should_exit = True
            worker.join(timeout=5)
            engine.dispose()
            assert not worker.is_alive()
