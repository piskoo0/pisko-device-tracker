"""Local evidence and revocation helpers for an isolated hardware run."""
import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def read_lab(path):
    root = path.resolve()
    build = (Path(__file__).resolve().parents[1] / "build").resolve()
    if root.parent != build or not root.name.startswith("owner-hardware-"):
        raise ValueError("Use the dedicated owner-hardware folder under build.")
    origin = (root / "ready.txt").read_text(encoding="ascii")
    if not origin.startswith("http://127.0.0.1:"):
        raise ValueError("The lab must use loopback.")
    preferences = root / "profile" / "PISKO Device Tracker" / "preferences.json"
    settings = json.loads(preferences.read_text(encoding="utf-8"))
    if settings["server"] != origin:
        raise ValueError("The lab server no longer matches the tracker profile.")
    return root, settings


def evidence(root, settings, mode):
    with sqlite3.connect(root / "local.db", timeout=3) as database:
        row = database.execute("SELECT name, revoked FROM devices WHERE id = ?", (settings["device"],)).fetchone()
        if not row or row[0] != "Hardware validation":
            raise ValueError("The disposable lab device is missing.")
        if mode == "revoke":
            database.execute("UPDATE devices SET revoked = 1 WHERE id = ?", (settings["device"],))
            print("Revoked the disposable local device.")
            return
        records = database.execute("SELECT data FROM reports WHERE device = ? ORDER BY timestamp",
                                   (settings["device"],)).fetchall()
    print(json.dumps({"enabled": settings["enabled"], "active": settings["active"], "paused": settings["paused"],
                      "registered_count": len(settings["usb"]), "revoked": bool(row[1])}))
    locations = []
    for (encoded,) in records:
        report = json.loads(encoded)
        utc = datetime.fromtimestamp(report["timestamp"], timezone.utc).isoformat()
        details = {"utc": utc, "kind": report["kind"], "status": report["status"],
                   "source": report.get("source"), "accuracy_m": report.get("accuracy")}
        print(json.dumps(details))
        if report["kind"] == "position" and report["latitude"] is not None and report["longitude"] is not None:
            source = report.get("source")
            provider = "Windows Location Services" if source == "windows" else "IP fallback" if source == "ip" else "Unspecified"
            locations.append(f"{utc}\nLatitude: {report['latitude']:.7f}\nLongitude: {report['longitude']:.7f}\n"
                             f"Accuracy: ±{report['accuracy']:.1f} meters\nProvider: {provider}\n")
    if mode == "local-report" and locations:
        report_path = root / "LOCAL-LOCATION-REPORT.txt"
        report_path.write_text("PISKO Device Tracker | Private local readings\n\n" +
                               "\n".join(locations), encoding="utf-8")
        print(f"Private coordinate report saved locally to {report_path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["summary", "local-report", "revoke"])
    parser.add_argument("lab", type=Path)
    args = parser.parse_args()
    root, settings = read_lab(args.lab)
    evidence(root, settings, args.mode)


if __name__ == "__main__":
    main()
