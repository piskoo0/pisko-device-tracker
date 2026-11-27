"""Production startup behind the Render free web service ingress."""
import os

import pyotp
from argon2 import extract_parameters
from sqlalchemy.engine import make_url


def configure(environment):
    raw = environment.get("PISKO_RENDER_DATABASE_URL")
    if not raw:
        raise ValueError("A Render PostgreSQL connection is required.")
    try:
        database = make_url(raw)
    except Exception:
        raise ValueError("The Render PostgreSQL connection is invalid.") from None
    if (database.get_backend_name() not in {"postgres", "postgresql"} or not database.host
            or "." in database.host or not database.host.startswith("dpg-") or not database.database):
        raise ValueError("Use the Render Postgres internal connection string.")
    database = database.set(drivername="postgresql+psycopg", query={"sslmode": "require"})

    try:
        password_hash = environment["PISKO_OWNER_HASH"]
        if not password_hash.startswith("$argon2id$"):
            raise ValueError
        extract_parameters(password_hash)
        pyotp.TOTP(environment["PISKO_TOTP_SECRET"]).byte_secret()
    except (KeyError, ValueError, TypeError):
        raise ValueError("The owner Argon2id hash and a valid TOTP seed are required.") from None
    port = int(environment.get("PORT", "10000"))
    if not 1 <= port <= 65535:
        raise ValueError("Render PORT is out of range.")
    environment["PISKO_DATABASE_URL"] = database.render_as_string(hide_password=False)
    environment["PISKO_REQUIRE_HTTPS"] = "1"
    environment["PISKO_REPORTING_GATE"] = "1"
    environment.pop("PISKO_LOCAL_OWNER", None)
    environment.pop("PISKO_DEV", None)
    return port


def main():
    import uvicorn
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    try:
        port = configure(os.environ)
    except (ValueError, TypeError) as error:
        raise SystemExit(str(error)) from None
    from pisko.backend import engine
    try:
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(1366948971)"))
            command.upgrade(Config("alembic.ini"), "head")
    except Exception:
        raise SystemExit("Render database migration failed. Check connection, TLS and database privileges.") from None
    # The Blueprint targets Render free web ingress, which has no private-network ingress.
    uvicorn.run("pisko.backend:app", host="0.0.0.0", port=port, workers=1,
                proxy_headers=True, forwarded_allow_ips="*", access_log=False)


if __name__ == "__main__":
    main()
