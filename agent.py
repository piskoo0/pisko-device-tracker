import asyncio
import ctypes
import hashlib
import json
import platform
import subprocess
import sys
import time
import winreg
from winrt.runtime import ApartmentType, init_apartment
from ctypes import wintypes
from pathlib import Path
from threading import Event

import httpx
from PySide6.QtCore import QAbstractNativeEventFilter, QTimer, QThread, Signal, QLockFile
from PySide6.QtGui import QAction, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFormLayout, QInputDialog, QLabel, QLineEdit, QMainWindow,
    QMenu, QMessageBox, QPushButton, QSpinBox, QSystemTrayIcon, QWidget,
)

from pisko.agent_core import (
    Activation, DEFAULTS, Queue, ROOT, TOKEN_FILE, authorization_revoked, dpapi, location,
    RetrySchedule, ip_estimate, register_usb, report, sync, validated_ip_endpoint, validated_server, volumes,
)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "PISKO Device Tracker"


def startup(enabled):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            command = [sys.executable]
            if not getattr(sys, "frozen", False):
                gui_python = Path(sys.executable).with_name("pythonw.exe")
                if gui_python.is_file():
                    command[0] = str(gui_python)
                command.append(str(Path(__file__).resolve()))
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline([*command, "--tray"]))
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass


def startup_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, APP_NAME)[0])
    except FileNotFoundError:
        return False


class DeviceChange(QAbstractNativeEventFilter):
    def __init__(self, action):
        super().__init__()
        self.action = action

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            native = wintypes.MSG.from_address(int(message))
            if native.message == 0x0219 and native.wParam in {0x8000, 0x8004, 7}:
                self.action()
        return False, 0


class Work(QThread):
    result = Signal(str)

    def __init__(self, preferences, queue, credential, collect, check_authorization):
        super().__init__()
        self.preferences = preferences
        self.queue = queue
        self.credential = credential
        self.collect = collect
        self.check_authorization = check_authorization
        self.cancel = Event()

    def run(self):
        try:
            status = ""
            if self.check_authorization and not self.cancel.is_set():
                revoked = authorization_revoked(self.preferences["server"], self.credential)
                if revoked:
                    self.result.emit("Device authorization revoked or invalid")
                    return
                if revoked is None and not self.collect:
                    self.result.emit("Server unreachable · authorization check deferred")
                    return
            if self.collect and not self.cancel.is_set():
                reading = asyncio.run(location(self.preferences["battery_saver"]))
                if self.cancel.is_set():
                    return
                endpoint = self.preferences["ip_endpoint"]
                if reading["status"] == "unavailable" and endpoint:
                    reading = ip_estimate(endpoint) or reading
                if self.cancel.is_set():
                    return
                self.queue.add(report("position", self.preferences["interval"], **reading))
                status = " · " + reading["status"].replace("_", " ")
            if not self.preferences["upload"]:
                return
            connection = sync(self.queue, self.preferences["server"], self.credential, self.cancel.is_set)
            self.result.emit(connection + status)
        except Exception as error:
            self.result.emit(f"Agent error ({type(error).__name__})")


class Window(QMainWindow):
    location_consent = Signal(int, bool)

    def __init__(self, app):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.location_consent.connect(self.on_consent)
        self.access_request = None
        self.access_generation = 0
        self.status = None
        self.status_text = ""
        self.resize(560, 420)
        self.config_path = ROOT / "preferences.json"
        self.credential_path = ROOT / "device.bin"
        self.config = DEFAULTS.copy()
        if self.config_path.exists():
            self.config.update(json.loads(self.config_path.read_text(encoding="utf-8")))
        self.queue = Queue(ROOT / "pending.db")
        self.worker = None
        self.clear_after_worker = False
        self.exit_after_worker = False
        self.pending = self.queue.pending()
        self.backoff = RetrySchedule()
        self.last_authorization = None
        self.activation = Activation()
        self.media_timer = QTimer(self, singleShot=True, interval=900)
        self.media_timer.timeout.connect(self.scan)
        self.filter = DeviceChange(self.media_timer.start)
        app.installNativeEventFilter(self.filter)
        self.last_collection = None
        self.setWindowIcon(QIcon(str(Path(__file__).parent / "installer" / "pisko.ico")))
        self.build_tray()
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.tick)
        self.reconcile = QTimer(self, interval=120000)
        self.reconcile.timeout.connect(self.scan)
        self.winId()
        QTimer.singleShot(0, self.scan)

    def build_settings(self):
        body = QWidget()
        form = QFormLayout(body)
        self.setCentralWidget(body)
        self.status = QLabel(self.status_text)
        self.status.setWordWrap(True)
        form.addRow("Status", self.status)
        self.server = QLineEdit(self.config["server"])
        form.addRow("Server", self.server)
        self.ip_endpoint = QLineEdit(self.config["ip_endpoint"])
        self.ip_endpoint.setPlaceholderText("Off unless you supply an HTTPS endpoint")
        form.addRow("IP location fallback", self.ip_endpoint)
        self.interval = QSpinBox()
        self.interval.setRange(60, 86400)
        self.interval.setValue(self.config["interval"])
        form.addRow("Report interval (seconds)", self.interval)
        self.saver = QCheckBox("Conserve battery")
        self.saver.setChecked(self.config["battery_saver"])
        form.addRow(self.saver)
        self.usb_mode = QCheckBox("Wait for a registered USB before tracking")
        self.usb_mode.setChecked(self.config["usb_mode"])
        form.addRow(self.usb_mode)
        self.auto = QCheckBox("Start when I sign in to Windows")
        self.auto.setChecked(startup_enabled())
        form.addRow(self.auto)
        self.notifications = QCheckBox("Show activation notices")
        self.notifications.setChecked(self.config["notifications"])
        form.addRow(self.notifications)
        for label, handler in (
            ("Save settings", self.save_settings), ("Enroll this PC", self.enroll),
            ("Register USB", self.register), ("Revoke USB", self.revoke),
            ("Enable location reporting", self.enable), ("Windows location settings", self.open_location_settings),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            form.addRow(button)
    def build_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        menu = QMenu(self)
        self.tray_status = menu.addAction("Starting")
        self.tray_status.setEnabled(False)
        menu.addSeparator()
        for label, handler in (("Open tracker", self.showNormal), ("Pause tracking", self.pause),
                               ("Resume tracking", self.resume), ("Disable tracking", self.disable),
                               ("Exit", self.exit)):
            action = QAction(label, self)
            action.triggered.connect(handler)
            menu.addAction(action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.showNormal() if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None)
        self.tray.show()

    def showNormal(self):
        if self.status is None:
            self.build_settings()
        super().showNormal()

    def set_status(self, text):
        if text == self.status_text:
            return
        self.status_text = text
        if self.status is not None:
            self.status.setText(text)
        self.tray.setToolTip(f"{APP_NAME} · {text}")
        self.tray_status.setText(text)

    def persist(self):
        temp = self.config_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.config, indent=2), encoding="utf-8")
        temp.replace(self.config_path)

    def save_settings(self):
        try:
            server = validated_server(self.server.text())
            if self.config["device"] and server != self.config["server"]:
                raise ValueError("Revoke this device from the old dashboard and reset local enrollment before changing servers.")
            endpoint = validated_ip_endpoint(self.ip_endpoint.text())
            if endpoint and endpoint != self.config["ip_endpoint"]:
                if QMessageBox.question(self, APP_NAME, "When Windows location is unavailable, query this endpoint? Its operator will see your public IP address.") != QMessageBox.StandardButton.Yes:
                    return False
            startup(self.auto.isChecked())
            self.config.update(server=server, ip_endpoint=endpoint, interval=self.interval.value(), battery_saver=self.saver.isChecked(),
                               usb_mode=self.usb_mode.isChecked(), notifications=self.notifications.isChecked())
            self.persist()
            self.tick()
            return True
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, APP_NAME, str(error))
            return False

    def credential(self):
        return dpapi(self.credential_path.read_bytes(), decrypt=True).decode()

    def enroll(self):
        if self.config["device"]:
            if QMessageBox.question(self, APP_NAME, "Replace local enrollment and delete unsent reports? Revoke the old enrollment in the dashboard.") != QMessageBox.StandardButton.Yes:
                return
            self.disable()
            self.config["device"] = ""
            self.credential_path.unlink(missing_ok=True)
            self.persist()
        if not self.save_settings():
            return
        code, accepted = QInputDialog.getText(self, APP_NAME, "One-time enrollment code", QLineEdit.EchoMode.Password)
        if not accepted:
            return
        try:
            with httpx.Client(timeout=6, trust_env=False) as client:
                response = client.post(self.config["server"] + "/api/enroll",
                                       json={"code": code.strip(), "name": platform.node()[:100]})
                response.raise_for_status()
            data = response.json()
            self.credential_path.write_bytes(dpapi(data["credential"].encode()))
            self.config["device"] = data["id"]
            self.persist()
            self.set_status("Enrolled · reporting disabled")
        except (httpx.HTTPError, OSError, ValueError, KeyError):
            QMessageBox.warning(self, APP_NAME, "Enrollment failed. Check the server and request a fresh code.")

    def register(self):
        attached = volumes()
        if not attached:
            QMessageBox.information(self, APP_NAME, "Insert a removable USB volume first.")
            return
        root, accepted = QInputDialog.getItem(self, APP_NAME, f"Choose a drive. A {TOKEN_FILE} file will be written to it.", list(attached), editable=False)
        if accepted:
            try:
                if volumes().get(root) != attached[root]:
                    raise OSError("Drive changed during registration.")
                reuse = (Path(root) / TOKEN_FILE).exists()
                if reuse and QMessageBox.question(self, APP_NAME, "Trust the existing PISKO USB key on this PC?") != QMessageBox.StandardButton.Yes:
                    return
                entry = register_usb(root, attached[root], reuse=reuse)
                if any(item["id"] == entry["id"] and item["serial"] == entry["serial"] for item in self.config["usb"]):
                    QMessageBox.information(self, APP_NAME, "This USB key is already registered.")
                    return
                self.config["usb"].append(entry)
                self.persist()
                self.scan()
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, APP_NAME, str(error))

    def revoke(self):
        choices = {f"{item['label']} · {item['id']}": item for item in self.config["usb"]}
        if not choices:
            return
        choice, accepted = QInputDialog.getItem(self, APP_NAME, "Revoke a USB on this PC", list(choices), editable=False)
        if accepted:
            self.config["usb"].remove(choices[choice])
            self.persist()
            self.scan()

    def open_location_settings(self):
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl("ms-settings:privacy-location"))

    def enable(self):
        if self.clear_after_worker:
            self.set_status("Finishing the previous tracking session")
            return
        if not self.config["device"]:
            QMessageBox.information(self, APP_NAME, "Enroll this PC first.")
            return
        if QMessageBox.question(self, APP_NAME, "Allow this PC to record and send its location and device status to the configured server?") != QMessageBox.StandardButton.Yes:
            return
        if self.access_request is not None:
            return
        from winrt.windows.devices.geolocation import Geolocator
        self.access_generation += 1
        attempt = self.access_generation
        try:
            self.access_request = Geolocator.request_access_async()
            self.access_request.completed = lambda operation, status: self.consent_completed(attempt, operation)
        except OSError:
            self.on_consent(attempt, False)

    def consent_completed(self, attempt, operation):
        from winrt.windows.devices.geolocation import GeolocationAccessStatus
        try:
            allowed = operation.get_results() == GeolocationAccessStatus.ALLOWED
        except (OSError, RuntimeError):
            allowed = False
        self.location_consent.emit(attempt, allowed)

    def on_consent(self, attempt, allowed):
        if attempt != self.access_generation:
            return
        self.access_request = None
        if not allowed:
            QMessageBox.warning(self, APP_NAME, "Windows did not grant location access. Review Windows location settings.")
            return
        self.config.update(enabled=True, paused=False)
        self.persist()
        self.last_collection = None
        self.last_authorization = None
        self.backoff.reset()
        self.activation = Activation()
        self.scan()

    def scan(self):
        registered = self.config["usb"]
        if registered and not self.reconcile.isActive():
            self.reconcile.start()
        if not registered:
            self.reconcile.stop()
        inserted, removed = self.activation.scan(volumes() if registered else {}, registered)
        if self.config["enabled"]:
            for key in inserted:
                self.config["active"] = True
                self.queue.add(report("activation", self.config["interval"], usb=key))
                if self.config["notifications"]:
                    self.tray.showMessage(APP_NAME, "Authorized USB detected.")
            for key in removed:
                self.queue.add(report("usb_removed", self.config["interval"], usb=key))
            if inserted or removed:
                self.pending = True
            if inserted:
                self.persist()
        self.tick()

    def pause(self):
        self.config["paused"] = True
        self.persist()
        self.timer.stop()
        if self.worker:
            self.worker.cancel.set()
        self.set_status("Paused")

    def resume(self):
        if not self.config["enabled"]:
            self.showNormal()
            return
        self.config["paused"] = False
        self.persist()
        self.last_collection = None
        self.last_authorization = None
        self.backoff.reset()
        self.tick()

    def disable(self):
        if self.access_request is not None:
            self.access_generation += 1
            request, self.access_request = self.access_request, None
            request.cancel()
        self.config.update(enabled=False, active=False, paused=False)
        self.persist()
        self.timer.stop()
        if self.worker:
            self.worker.cancel.set()
            self.clear_after_worker = True
        else:
            self.queue.clear()
            self.pending = False
        self.set_status("Reporting disabled")

    def on_result(self, result):
        if not self.config["enabled"] or self.clear_after_worker:
            return
        if result.startswith("Device authorization revoked"):
            self.disable()
            self.set_status(result)
            return
        if self.config["paused"] or self.worker.cancel.is_set():
            return
        if result.startswith("Connected"):
            self.last_authorization = time.monotonic()
            self.backoff.reset()
        else:
            self.backoff.fail(time.monotonic())
        self.set_status(result)

    def work_finished(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()
        if self.clear_after_worker:
            self.queue.clear()
            self.clear_after_worker = False
        self.pending = self.queue.pending()
        if self.exit_after_worker:
            QApplication.quit()
        elif self.config["enabled"]:
            self.tick()

    def tick(self):
        if not self.config["enabled"]:
            self.set_status("Reporting disabled")
            return
        if self.config["paused"]:
            self.set_status("Paused")
            return
        if self.config["usb_mode"] and not self.config["active"]:
            self.set_status("Waiting for an authorized USB")
            return
        if self.worker is not None:
            return
        now = time.monotonic()
        interval = max(self.config["interval"], 900 if self.config["battery_saver"] else 60)
        collection_due = now if self.last_collection is None else self.last_collection + interval
        authorization_due = now if self.last_authorization is None else self.last_authorization + 300
        network_due = max(self.backoff.ready_at, now if self.pending else authorization_due)
        due = min(collection_due, network_due)
        if due > now:
            self.timer.start(max(1, int((due - now) * 1000 + 1)))
            return
        collect = now >= collection_due
        check = now >= authorization_due and now >= self.backoff.ready_at and not self.pending
        upload = now >= self.backoff.ready_at
        try:
            credential = self.credential()
        except (OSError, UnicodeError):
            self.set_status("Enrollment credentials unavailable")
            return
        if collect:
            self.last_collection = now
        self.worker = Work({**self.config, "interval": interval, "upload": upload},
                           self.queue, credential, collect, check)
        self.worker.result.connect(self.on_result)
        self.worker.finished.connect(self.work_finished)
        self.worker.start()

    def closeEvent(self, event):
        event.ignore()
        self.hide()

    def exit(self):
        self.timer.stop()
        if self.worker:
            self.exit_after_worker = True
            self.worker.cancel.set()
        else:
            QApplication.quit()


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    init_apartment(ApartmentType.SINGLE_THREADED)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(str(ROOT / "instance.lock"))
    lock.setStaleLockTime(0)
    endpoint = "PiskoTracker-" + hashlib.sha256(str(ROOT).lower().encode()).hexdigest()[:24]
    if not lock.tryLock(0):
        if "--tray" not in sys.argv:
            existing = QLocalSocket()
            existing.connectToServer(endpoint)
            existing.waitForConnected(700)
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    mutex = kernel.CreateMutexW(None, False, r"Local\PiskoDeviceTrackerApplication")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    window = Window(app)
    listener = QLocalServer()
    listener.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    if listener.listen(endpoint):
        def show_settings():
            while listener.hasPendingConnections():
                connection = listener.nextPendingConnection()
                connection.disconnectFromServer()
                connection.deleteLater()
            window.showNormal()
            window.raise_()
            window.activateWindow()
        listener.newConnection.connect(show_settings)
    if "--smoke-test" in sys.argv:
        QTimer.singleShot(300, window.exit)
    if "--tray" not in sys.argv:
        window.showNormal()
    try:
        app.exec()
    finally:
        listener.close()
        kernel.CloseHandle(mutex)
        lock.unlock()


if __name__ == "__main__":
    main()
