"""Prepare a private, loopback-only profile and summarize real observations without coordinates."""
import argparse
import json
import os
from pathlib import Path
import socket
import sqlite3
from datetime import datetime, timezone


def prepare(root):
    from pisko.agent_core import DEFAULTS, dpapi
    import uvicorn

    root.mkdir(parents=True, exist_ok=False)
    profile = root / "profile" / "PISKO Device Tracker"
    profile.mkdir(parents=True)
    os.environ["PISKO_DATABASE_URL"] = "sqlite:///" + (root / "local.db").as_posix()
    set_local_owner_environment()
    from pisko import backend
    from sqlalchemy.orm import Session
    backend.Base.metadata.create_all(backend.engine)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        server = "http://127.0.0.1:" + str(listener.getsockname()[1])
        with Session(backend.engine) as db:
            code = backend.token(db, "enroll", 600)
            db.commit()
            device = backend.enroll(backend.Enrollment(code=code, name="Hardware validation"), db)
        (profile / "device.bin").write_bytes(dpapi(device["credential"].encode()))
        settings = {**DEFAULTS, "server": server, "device": device["id"], "battery_saver": False, "interval": 60}
        (profile / "preferences.json").write_text(json.dumps(settings), encoding="utf-8")
        (root / "ready.txt").write_text(server, encoding="ascii")
        uvicorn.Server(uvicorn.Config(backend.app, access_log=False)).run(sockets=[listener])


def set_local_owner_environment():
    for name in ("PISKO_OWNER_HASH", "PISKO_TOTP_SECRET", "PISKO_DEV", "PISKO_REQUIRE_HTTPS"):
        os.environ.pop(name, None)
    os.environ["PISKO_LOCAL_OWNER"] = "1"


def serve(root):
    from hardware_evidence import read_lab
    from urllib.parse import urlsplit
    import uvicorn

    read_lab(root)
    origin = urlsplit((root / "ready.txt").read_text(encoding="ascii"))
    if origin.scheme != "http" or origin.hostname != "127.0.0.1" or not origin.port:
        raise ValueError("The lab must bind to its original loopback endpoint.")
    os.environ["PISKO_DATABASE_URL"] = "sqlite:///" + (root / "local.db").as_posix()
    set_local_owner_environment()
    uvicorn.run("pisko.backend:app", host="127.0.0.1", port=origin.port, proxy_headers=False, access_log=False)


def summary(root):
    profile = root / "profile" / "PISKO Device Tracker"
    settings = json.loads((profile / "preferences.json").read_text(encoding="utf-8"))
    print(json.dumps({key: settings[key] for key in ("enabled", "active", "paused")}))
    with sqlite3.connect(root / "local.db") as db:
        for data, in db.execute("SELECT data FROM reports ORDER BY timestamp"):
            report = json.loads(data)
            print(json.dumps({"utc": datetime.fromtimestamp(report["timestamp"], timezone.utc).isoformat(),
                              "kind": report["kind"], "status": report["status"], "accuracy_m": report.get("accuracy"),
                              "source": report.get("source")}))
    if (profile / "pending.db").exists():
        with sqlite3.connect(profile / "pending.db") as db:
            print(json.dumps({"queued_count": db.execute("SELECT count(*) FROM queue").fetchone()[0]}))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "summary", "serve"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.path.resolve())
    elif args.action == "serve":
        serve(args.path.resolve())
    else:
        summary(args.path.resolve())


if __name__ == "__main__":
    main()
