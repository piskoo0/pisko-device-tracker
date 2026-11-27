import asyncio
import hashlib
import logging
import math
import os
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Annotated, Literal
from uuid import UUID

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import JSON, Boolean, Float, Integer, String, create_engine, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

DAY = 86400
hasher = PasswordHasher()
database_url = os.environ.get("PISKO_DATABASE_URL", "sqlite:///pisko.db")
engine = create_engine(database_url, pool_pre_ping=True)


class Base(DeclarativeBase):
    pass


class Secret(Base):
    __tablename__ = "secrets"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(16), index=True)
    expires: Mapped[float] = mapped_column(Float, index=True)


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    seen: Mapped[float] = mapped_column(Float, default=0)
    latest_fix: Mapped[dict | None] = mapped_column(JSON, default=None)
    latest_report: Mapped[dict | None] = mapped_column(JSON, default=None)


class Report(Base):
    __tablename__ = "reports"
    device: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    timestamp: Mapped[float] = mapped_column(Float, index=True)
    data: Mapped[dict] = mapped_column(JSON)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[float] = mapped_column(Float, index=True)
    kind: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(String(160))


class Config(Base):
    __tablename__ = "config"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class Credentials(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(pattern=r"^[0-9]{6}$")


class Enrollment(BaseModel):
    code: str = Field(min_length=32, max_length=128)
    name: str = Field(min_length=1, max_length=100)


class Reading(BaseModel):
    id: UUID
    timestamp: float = Field(gt=0, allow_inf_nan=False)
    kind: Literal["position", "activation", "usb_removed"]
    status: Literal["precise", "approximate", "unavailable", "permission_denied"] = "unavailable"
    source: Literal["windows", "ip"] | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    accuracy: float | None = Field(default=None, gt=0, le=40000000, allow_inf_nan=False)
    battery: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    os: str = Field(default="Windows", max_length=100)
    usb: str | None = Field(default=None, pattern=r"^[0-9a-f]{12}$")
    interval: int = Field(default=300, ge=60, le=86400)

    @model_validator(mode="after")
    def validate_fix(self):
        values = (self.latitude, self.longitude, self.accuracy)
        if self.source == "ip" and (self.status != "approximate" or self.accuracy is None or self.accuracy < 1000):
            raise ValueError("IP estimates require approximate status and at least 1000 meters uncertainty")
        if self.status in ("precise", "approximate"):
            if self.kind != "position" or any(value is None for value in values):
                raise ValueError("Location requires coordinates and accuracy")
            if self.status == "precise" and self.accuracy > 100:
                raise ValueError("Precise location requires accuracy within 100 meters")
        elif any(value is not None for value in values):
            raise ValueError("Unavailable location cannot include coordinates")
        if self.kind != "position" and self.usb is None:
            raise ValueError("USB event requires a USB identifier")
        return self


class Preferences(BaseModel):
    retention_days: int = Field(default=30, ge=1, le=90)
    notifications: bool = True


class Fence(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius: float = Field(ge=50, le=100000)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def audit(db, kind, detail):
    db.add(Event(timestamp=time.time(), kind=kind, detail=detail))


def token(db, purpose, duration):
    value = secrets.token_urlsafe(32)
    db.add(Secret(digest=digest(value), purpose=purpose, expires=time.time() + duration))
    return value


def read_config(db, key, default=None):
    row = db.get(Config, key)
    return row.data if row else default


def retention(db):
    return read_config(db, "preferences", Preferences().model_dump())["retention_days"]


def purge(db):
    now = time.time()
    cutoff = now - DAY * retention(db)
    db.execute(delete(Report).where(Report.timestamp < cutoff))
    db.execute(delete(Secret).where(Secret.expires < now))
    db.execute(delete(Event).where(Event.timestamp < now - 90 * DAY))
    for device in db.scalars(select(Device)):
        if device.latest_fix and device.latest_fix["timestamp"] < cutoff:
            device.latest_fix = None
        if device.latest_report and device.latest_report["timestamp"] < cutoff:
            device.latest_report = None


@asynccontextmanager
async def lifespan(app):
    if os.environ.get("PISKO_DEV") == "1":
        Base.metadata.create_all(engine)
    async def maintenance():
        def maintain():
            with Session(engine) as db:
                purge(db)
                db.commit()
        while True:
            try:
                await asyncio.to_thread(maintain)
            except Exception:
                logging.getLogger("pisko").exception("Retention maintenance failed")
            await asyncio.sleep(3600)

    task = asyncio.create_task(maintenance())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = FastAPI(title="PISKO Device Tracker", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
limits = defaultdict(deque)
limit_lock = Lock()
password_slots = BoundedSemaphore(2)


@app.middleware("http")
async def request_limits(request, call_next):
    if request.method == "GET" and request.url.path == "/healthz":
        return await call_next(request)
    if os.environ.get("PISKO_REQUIRE_HTTPS") == "1" and request.url.scheme != "https":
        return Response(status_code=400)
    if request.url.path.startswith("/api/"):
        address = request.client.host if request.client else "unknown"
        if request.url.scheme != "https" and (os.environ.get("PISKO_REQUIRE_HTTPS") == "1" or address not in {"127.0.0.1", "::1", "testclient"}):
            return Response(status_code=400)
        group = request.url.path if request.url.path in {"/api/login", "/api/enroll"} else "api"
        now = time.monotonic()
        with limit_lock:
            if len(limits) > 2048:
                for key in [key for key, times in limits.items() if now - times[-1] >= 60]:
                    del limits[key]
            key = (address, group)
            if key not in limits and len(limits) >= 4096:
                return Response(status_code=429)
            times = limits[key]
            while times and now - times[0] >= 60:
                times.popleft()
            if len(times) >= (240 if group == "api" else 6):
                return Response(status_code=429, headers={"Retry-After": "60"})
            times.append(now)
        if (os.environ.get("PISKO_REPORTING_GATE") == "1" and os.environ.get("PISKO_EXTERNAL_REPORTING") != "1"
                and request.url.path.rstrip("/") in {"/api/enrollment", "/api/enroll", "/api/reports", "/api/device/status"}):
            return Response(status_code=503, headers={"Cache-Control": "no-store"})
        if request.headers.get("transfer-encoding"):
            return Response(status_code=411)
        length = request.headers.get("content-length", "0")
        if not length.isascii() or not length.isdecimal() or len(length) > 5 or int(length) > 8192:
            return Response(status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; "
        "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


def db_session():
    with Session(engine) as db:
        yield db


DB = Annotated[Session, Depends(db_session)]


def bearer(authorization: Annotated[str, Header()] = ""):
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer" or not 32 <= len(value) <= 128:
        raise HTTPException(401, "Authentication required")
    return digest(value)


Auth = Annotated[str, Depends(bearer)]


def owner(db: DB, auth: Auth):
    row = db.get(Secret, auth)
    if not row or row.purpose != "session" or row.expires <= time.time():
        raise HTTPException(401, "Session expired or invalid")
    return auth


Owner = Annotated[str, Depends(owner)]


@app.post("/api/login")
def login(body: Credentials, db: DB, request: Request):
    generation = None
    password_hash = os.environ.get("PISKO_OWNER_HASH")
    otp_secret = os.environ.get("PISKO_TOTP_SECRET")
    if not password_hash and not otp_secret and os.environ.get("PISKO_LOCAL_OWNER") == "1" and os.name == "nt":
        if not request.client or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(403, "Local owner sign-in requires loopback")
        record = db.get(Config, "local_owner")
        if record:
            from pisko.local_owner import unwrap
            try:
                password_hash, otp_secret, generation = unwrap(record.data)
            except (OSError, ValueError, KeyError, TypeError):
                raise HTTPException(503, "Local owner credentials are unavailable")
    if not password_hash or not otp_secret:
        raise HTTPException(503, "Owner authentication is unconfigured")
    if not password_slots.acquire(blocking=False):
        raise HTTPException(429, "Sign-in is busy. Try again shortly.", headers={"Retry-After": "5"})
    try:
        hasher.verify(password_hash, body.password)
    except VerificationError:
        audit(db, "login_denied", "Owner authentication")
        db.commit()
        raise HTTPException(401, "Invalid credentials")
    finally:
        password_slots.release()
    from datetime import datetime, timezone
    instant = datetime.now(timezone.utc)
    totp = pyotp.TOTP(otp_secret)
    if not totp.verify(body.code, for_time=instant):
        audit(db, "login_denied", "Owner authentication")
        db.commit()
        raise HTTPException(401, "Invalid credentials")
    if generation is not None:
        lock = db.execute(update(Config).where(
            Config.key == "local_owner", Config.data["generation"].as_string() == generation
        ).values(data=Config.data))
        if lock.rowcount != 1:
            raise HTTPException(401, "Owner credentials changed. Sign in again.")
    marker = digest(f"totp:{totp.timecode(instant)}")
    db.add(Secret(digest=marker, purpose="otp", expires=time.time() + 60))
    value = token(db, "session", 8 * 3600)
    audit(db, "login", "Owner session")
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(401, "Use a fresh authenticator code")
    return {"token": value}


@app.post("/api/logout")
def logout(db: DB, session: Owner):
    db.execute(delete(Secret).where(Secret.digest == session))
    db.commit()
    return {"ok": True}


@app.post("/api/enrollment")
def issue_enrollment(db: DB, session: Owner):
    value = token(db, "enroll", 600)
    audit(db, "enrollment_issued", "Valid for ten minutes")
    db.commit()
    return {"code": value}


@app.post("/api/enroll")
def enroll(body: Enrollment, db: DB):
    consumed = db.execute(delete(Secret).where(
        Secret.digest == digest(body.code), Secret.purpose == "enroll", Secret.expires > time.time()
    ))
    if consumed.rowcount != 1:
        raise HTTPException(401, "Invalid or expired enrollment code")
    credential = secrets.token_urlsafe(48)
    device = Device(id=secrets.token_hex(16), digest=digest(credential), name=body.name)
    db.add(device)
    audit(db, "enrolled", device.name)
    db.commit()
    return {"id": device.id, "credential": credential}


def evaluate_fences(db, device, data):
    if not read_config(db, "preferences", Preferences().model_dump())["notifications"]:
        return
    if time.time() - data["timestamp"] > max(900, data["interval"] * 3):
        return
    for fence in db.scalars(select(Config).where(Config.key.like("fence:%"))):
        center = fence.data
        lat1, lat2 = map(math.radians, (center["latitude"], data["latitude"]))
        delta = math.radians(data["longitude"] - center["longitude"])
        a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta / 2) ** 2
        distance = 12742000 * math.asin(math.sqrt(min(1, a)))
        if abs(distance - center["radius"]) <= data["accuracy"]:
            continue
        key = f"state:{device.id}:{fence.key[6:]}"
        inside = distance < center["radius"]
        previous = read_config(db, key)
        if previous is not None and previous["inside"] != inside:
            audit(db, "geofence_enter" if inside else "geofence_exit", f"{device.name} / {center['name']}")
        db.merge(Config(key=key, data={"inside": inside}))


@app.get("/api/device/status")
def device_status(db: DB, auth: Auth):
    device = db.scalar(select(Device).where(Device.digest == auth, Device.revoked.is_(False)))
    if not device:
        raise HTTPException(401, "Device credential invalid or revoked")
    return {"authorized": True}


@app.post("/api/reports")
def receive(body: Reading, db: DB, auth: Auth):
    now = time.time()
    if body.timestamp > now + 120:
        raise HTTPException(422, "Report timestamp is in the future")
    if body.timestamp < now - retention(db) * DAY:
        raise HTTPException(410, "Report expired")
    # The conditional write serializes ingestion with revocation and other reports.
    claim = db.execute(update(Device).where(Device.digest == auth, Device.revoked.is_(False)).values(seen=Device.seen))
    if claim.rowcount != 1:
        raise HTTPException(401, "Device credential invalid or revoked")
    device = db.scalar(select(Device).where(Device.digest == auth))
    report_id = str(body.id)
    data = body.model_dump(mode="json")
    existing = db.get(Report, (device.id, report_id))
    if existing:
        if Reading.model_validate(existing.data).model_dump(mode="json") != data:
            raise HTTPException(409, "Report identifier already used")
        return {"duplicate": True}
    device.seen = now
    db.add(Report(device=device.id, id=report_id, timestamp=body.timestamp, data=data))
    if body.kind == "position":
        if not device.latest_report or body.timestamp > device.latest_report["timestamp"]:
            device.latest_report = data
        if body.latitude is not None and (not device.latest_fix or body.timestamp > device.latest_fix["timestamp"]):
            device.latest_fix = data
            evaluate_fences(db, device, data)
    else:
        audit(db, body.kind, f"{device.name} / {body.usb}")
    db.commit()
    return {"duplicate": False}


@app.get("/api/devices")
def devices(db: DB, session: Owner):
    now = time.time()
    cutoff = now - retention(db) * DAY
    result = []
    for row in db.scalars(select(Device).order_by(Device.name)):
        latest = row.latest_report or {}
        fix = row.latest_fix if row.latest_fix and row.latest_fix["timestamp"] >= cutoff else None
        timeout = max(900, latest.get("interval", 300) * 3)
        status = "unavailable"
        if fix:
            stale = now - fix["timestamp"] > timeout or (latest.get("timestamp", 0) > fix["timestamp"] and latest.get("latitude") is None)
            status = "stale" if stale else fix["status"]
        result.append({"id": row.id, "name": row.name, "revoked": row.revoked, "online": bool(row.seen and not row.revoked and now - row.seen <= timeout),
                       "seen": row.seen or None, "fix": fix, "latest": latest if latest.get("timestamp", 0) >= cutoff else None, "status": status})
    return result


@app.delete("/api/devices/{device_id}")
def revoke(device_id: str, db: DB, session: Owner):
    row = db.get(Device, device_id)
    if not row:
        raise HTTPException(404)
    row.revoked = True
    audit(db, "revoked", row.name)
    db.commit()
    return {"ok": True}


@app.get("/api/history")
def history(db: DB, session: Owner, device: str | None = None, before: float | None = None):
    query = select(Report).where(Report.timestamp >= time.time() - retention(db) * DAY)
    if device:
        query = query.where(Report.device == device)
    if before is not None:
        query = query.where(Report.timestamp < before)
    return [{"device": row.device, **row.data} for row in db.scalars(query.order_by(Report.timestamp.desc()).limit(250))]


@app.get("/api/events")
def events(db: DB, session: Owner):
    return [{"timestamp": row.timestamp, "kind": row.kind, "detail": row.detail}
            for row in db.scalars(select(Event).where(Event.timestamp >= time.time() - 90 * DAY).order_by(Event.id.desc()).limit(250))]


@app.get("/api/settings")
def settings(db: DB, session: Owner):
    return read_config(db, "preferences", Preferences().model_dump())


@app.put("/api/settings")
def set_settings(body: Preferences, db: DB, session: Owner):
    db.merge(Config(key="preferences", data=body.model_dump()))
    db.flush()
    purge(db)
    audit(db, "settings_updated", "Retention and notifications")
    db.commit()
    return body


@app.get("/api/fences")
def fences(db: DB, session: Owner):
    return [{"id": row.key[6:], **row.data} for row in db.scalars(select(Config).where(Config.key.like("fence:%")))]


@app.post("/api/fences")
def add_fence(body: Fence, db: DB, session: Owner):
    key = secrets.token_hex(12)
    db.add(Config(key="fence:" + key, data=body.model_dump()))
    audit(db, "geofence_added", body.name)
    db.commit()
    return {"id": key}


@app.delete("/api/fences/{fence_id}")
def remove_fence(fence_id: str, db: DB, session: Owner):
    if len(fence_id) != 24 or any(char not in "0123456789abcdef" for char in fence_id):
        raise HTTPException(404)
    db.execute(delete(Config).where(
        (Config.key == "fence:" + fence_id) | Config.key.like("state:%:" + fence_id)
    ))
    audit(db, "geofence_removed", fence_id)
    db.commit()
    return {"ok": True}


@app.get("/healthz")
def health(db: DB):
    db.execute(select(1))
    return Response(status_code=200, headers={"Cache-Control": "no-store"})


dashboard = Path(__file__).resolve().parents[1] / "dashboard" / "dist"
if dashboard.is_dir():
    app.mount("/", StaticFiles(directory=dashboard, html=True), name="dashboard")
