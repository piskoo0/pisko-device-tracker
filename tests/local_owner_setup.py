"""Show owner enrollment solely on the local Windows desktop."""
import argparse
import io
import os
from pathlib import Path

import pyotp
import qrcode
from argon2 import PasswordHasher
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)
from sqlalchemy import delete
from sqlalchemy.orm import Session

from hardware_evidence import read_lab
from pisko.local_owner import wrap


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lab", type=Path)
    root, _ = read_lab(parser.parse_args().lab)
    os.environ["PISKO_DATABASE_URL"] = "sqlite:///" + (root / "local.db").as_posix()
    from pisko.backend import Config, Secret, audit, engine
    with Session(engine) as db:
        reset = db.get(Config, "local_owner") is not None

    app = QApplication([])
    dialog = QDialog()
    from PySide6.QtCore import Qt
    dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    dialog.setWindowTitle("PISKO Device Tracker | Local owner setup")
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("Reset the existing owner account" if reset else "Set up the owner account"))
    instructions = QLabel("Scan the QR in your iPhone authenticator app. Enter a new passphrase and the current six-digit code. "
                          "Keep this window private.")
    instructions.setWordWrap(True)
    layout.addWidget(instructions)
    seed = pyotp.random_base32()
    otp = pyotp.TOTP(seed)
    uri = otp.provisioning_uri(name="Owner", issuer_name="PISKO Device Tracker")
    image = io.BytesIO()
    qrcode.make(uri, box_size=5, border=4).save(image, format="PNG")
    pixmap = QPixmap()
    pixmap.loadFromData(image.getvalue(), "PNG")
    qr = QLabel()
    qr.setPixmap(pixmap)
    layout.addWidget(qr)
    form = QFormLayout()
    passphrase, confirm, code = QLineEdit(), QLineEdit(), QLineEdit()
    passphrase.setEchoMode(QLineEdit.EchoMode.Password)
    confirm.setEchoMode(QLineEdit.EchoMode.Password)
    code.setMaxLength(6)
    form.addRow("Passphrase (14+ characters)", passphrase)
    form.addRow("Confirm passphrase", confirm)
    form.addRow("Authenticator code", code)
    layout.addLayout(form)
    buttons = QHBoxLayout()
    save = QPushButton("Reset owner" if reset else "Save owner")
    cancel = QPushButton("Cancel")
    buttons.addWidget(save)
    buttons.addWidget(cancel)
    layout.addLayout(buttons)
    cancel.clicked.connect(dialog.reject)

    def commit():
        if not 14 <= len(passphrase.text()) <= 256 or passphrase.text() != confirm.text():
            QMessageBox.warning(dialog, "Passphrase", "Use 14–256 characters and enter the same passphrase twice.")
            return
        value = code.text()
        if len(value) != 6 or not value.isascii() or not value.isdecimal() or not otp.verify(value):
            QMessageBox.warning(dialog, "Authenticator", "Enter the current six-digit code from the scanned account.")
            return
        if reset and QMessageBox.question(dialog, "Confirm reset", "Replace both owner credentials and sign out existing owner sessions?") != QMessageBox.StandardButton.Yes:
            return
        try:
            sealed = wrap(PasswordHasher().hash(passphrase.text()), seed)
            with Session(engine) as db:
                db.merge(Config(key="local_owner", data=sealed))
                db.flush()
                db.execute(delete(Secret).where(Secret.purpose.in_(["session", "otp", "enroll"])))
                audit(db, "owner_reset" if reset else "owner_configured", "Local Windows enrollment")
                db.commit()
        except Exception:
            QMessageBox.warning(dialog, "Owner setup", "The local credentials could not be saved.")
            return
        passphrase.clear()
        confirm.clear()
        code.clear()
        qr.clear()
        QMessageBox.information(dialog, "Owner ready", "Saved. Sign in on the local dashboard with a fresh authenticator code.")
        dialog.accept()

    save.clicked.connect(commit)
    dialog.showNormal()
    dialog.raise_()
    dialog.activateWindow()
    dialog.exec()


if __name__ == "__main__":
    main()
