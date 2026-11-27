"""Start the loopback service or apply migrations using mounted secrets."""
import os
import sys
from pathlib import Path

from sqlalchemy.engine import make_url

SECRETS = Path("/run/secrets")


def mount_secret(name):
    return (SECRETS / name).read_text(encoding="utf-8").strip()


def main(action):
    raw_url = mount_secret("database_url")
    database = make_url(raw_url)
    if database.drivername != "postgresql+psycopg" or database.query.get("sslmode") != "verify-full":
        raise SystemExit("Production database requires PostgreSQL with sslmode=verify-full.")
    os.environ["PISKO_DATABASE_URL"] = raw_url
    if action == "migrate":
        from alembic import command
        from alembic.config import Config
        command.upgrade(Config("/app/alembic.ini"), "head")
    elif action == "serve":
        import uvicorn
        os.environ["PISKO_OWNER_HASH"] = mount_secret("owner_hash")
        os.environ["PISKO_TOTP_SECRET"] = mount_secret("totp_secret")
        os.environ["PISKO_REQUIRE_HTTPS"] = "1"
        os.environ.pop("PISKO_DEV", None)
        uvicorn.run("pisko.backend:app", host="127.0.0.1", port=8765, workers=1,
                    proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=False)
    else:
        raise SystemExit("Use migrate or serve.")


if __name__ == "__main__":
    main(sys.argv[1])
