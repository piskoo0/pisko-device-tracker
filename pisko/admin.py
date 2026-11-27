import argparse
import getpass

import pyotp
import qrcode
from argon2 import PasswordHasher


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["configure", "purge"])
    args = parser.parse_args()
    if args.action == "purge":
        from pisko.backend import engine, purge, Session
        with Session(engine) as db:
            purge(db)
            db.commit()
        return
    password = getpass.getpass("Owner passphrase (minimum 14 characters): ")
    if not 14 <= len(password) <= 256 or getpass.getpass("Confirm owner passphrase: ") != password:
        raise SystemExit("Passphrase length or confirmation invalid.")
    secret = pyotp.random_base32()
    uri = pyotp.TOTP(secret).provisioning_uri(name="Owner", issuer_name="PISKO Device Tracker")
    qr = qrcode.QRCode(border=2)
    qr.add_data(uri)
    qr.print_ascii(tty=False)
    print("Scan the QR code in your authenticator. Keep these environment values private.")
    print("PISKO_OWNER_HASH=" + PasswordHasher().hash(password))
    print("PISKO_TOTP_SECRET=" + secret)


if __name__ == "__main__":
    main()
