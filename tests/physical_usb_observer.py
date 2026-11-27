"""Read-only observation of mounted removable volumes and Windows notifications."""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget

from agent import DeviceChange
from pisko.agent_core import volumes


def observe(filename):
    app = QApplication([])
    window = QWidget()
    window.winId()
    present = volumes()
    started = time.monotonic()
    evidence = Path(filename)

    def emit(event, **details):
        with evidence.open("a", encoding="utf-8") as output:
            output.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), "event": event, **details}) + "\n")

    def scan(trigger):
        nonlocal present
        now = volumes()
        added = sorted(root for root in now if present.get(root) != now[root])
        removed = sorted(root for root in present if now.get(root) != present[root])
        if added or removed:
            emit("volume_delta", trigger=trigger, added=added, removed=removed)
        present = now

    debounce = QTimer(interval=250, singleShot=True)
    debounce.timeout.connect(lambda: scan("WM_DEVICECHANGE"))
    def notify():
        emit("native_notification")
        debounce.start()
    events = DeviceChange(notify)
    app.installNativeEventFilter(events)
    periodic = QTimer(interval=2000)
    periodic.timeout.connect(lambda: scan("periodic"))
    periodic.start()
    QTimer.singleShot(15 * 60 * 1000, app.quit)
    emit("ready", drive_letters=sorted(present))
    app.exec()
    emit("finished", seconds=round(time.monotonic() - started))


if __name__ == "__main__":
    observe(sys.argv[1])
