"""Generate a Workers owner access key and authenticator QR on the local desktop."""
import base64
import hashlib
import io
import secrets

import pyotp
import qrcode
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout


def main():
    app = QApplication([])
    dialog = QDialog()
    dialog.setWindowTitle("PISKO | Cloudflare owner setup")
    dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
    layout = QVBoxLayout(dialog)
    key = secrets.token_urlsafe(32)
    seed = base64.b32encode(secrets.token_bytes(20)).decode()
    digest = hashlib.sha256(key.encode()).hexdigest()
    otp = pyotp.TOTP(seed)
    image = io.BytesIO()
    qrcode.make(otp.provisioning_uri("Owner", issuer_name="PISKO Cloudflare"), box_size=5, border=4).save(image, format="PNG")
    pixmap = QPixmap()
    pixmap.loadFromData(image.getvalue(), "PNG")
    qr = QLabel()
    qr.setPixmap(pixmap)
    layout.addWidget(QLabel("Scan the QR, then verify a six-digit code. Keep this window private."))
    layout.addWidget(qr)
    code = QLineEdit()
    code.setMaxLength(6)
    layout.addWidget(code)
    verify = QPushButton("Verify authenticator code")
    layout.addWidget(verify)
    status = QLabel()
    layout.addWidget(status)
    copied = set()
    buttons = []
    for title, value in [
        ("Copy owner access key for your password manager", key),
        ("Copy PISKO_OWNER_KEY_HASH for the Worker secret", digest),
        ("Copy PISKO_TOTP_SECRET for the Worker secret", seed),
    ]:
        button = QPushButton(title)
        button.setEnabled(False)
        def copy_value(checked=False, credential=value):
            app.clipboard().setText(credential)
            copied.add(credential)
            status.setText("Copied. Paste into the intended destination.")
        button.clicked.connect(copy_value)
        buttons.append(button)
        layout.addWidget(button)

    def verify_code():
        value = code.text()
        if len(value) == 6 and value.isascii() and value.isdecimal() and otp.verify(value):
            for button in buttons:
                button.setEnabled(True)
            code.clear()
            verify.setEnabled(False)
            status.setText("Authenticator verified. Save and transfer values before closing.")
        else:
            status.setText("Use a current authenticator code.")

    verify.clicked.connect(verify_code)
    dialog.exec()
    if app.clipboard().text() in copied:
        app.clipboard().clear()


if __name__ == "__main__":
    main()
