CREATE TABLE tokens (
    digest TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('session', 'enroll', 'otp')),
    owner_version TEXT NOT NULL,
    expires REAL NOT NULL
);
CREATE INDEX tokens_expiration ON tokens(expires);
CREATE TABLE otp_attempts (
    minute INTEGER PRIMARY KEY,
    attempts INTEGER NOT NULL
);
CREATE TABLE devices (
    id TEXT PRIMARY KEY,
    digest TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    enrollment_digest TEXT,
    revoked INTEGER NOT NULL DEFAULT 0,
    seen REAL NOT NULL DEFAULT 0,
    latest_fix TEXT,
    fix_at REAL,
    latest_report TEXT,
    report_at REAL
);
CREATE INDEX devices_fix_expiration ON devices(fix_at);
CREATE INDEX devices_report_expiration ON devices(report_at);
CREATE TABLE reports (
    device TEXT NOT NULL REFERENCES devices(id),
    id TEXT NOT NULL,
    timestamp REAL NOT NULL,
    received REAL NOT NULL,
    data TEXT NOT NULL,
    fence_candidates TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (device, id)
);
CREATE INDEX history_time ON reports(timestamp DESC);
CREATE INDEX history_device_time ON reports(device, timestamp DESC);
CREATE TABLE events (
    id INTEGER PRIMARY KEY,
    timestamp REAL NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX events_expiration ON events(timestamp);
CREATE TABLE settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    retention_days INTEGER NOT NULL CHECK (retention_days BETWEEN 1 AND 90),
    notifications INTEGER NOT NULL CHECK (notifications IN (0, 1))
);
INSERT INTO settings VALUES (1, 30, 1);
CREATE TABLE fences (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    radius REAL NOT NULL
);
CREATE TABLE fence_state (
    device TEXT NOT NULL REFERENCES devices(id),
    fence TEXT NOT NULL REFERENCES fences(id) ON DELETE CASCADE,
    inside INTEGER NOT NULL CHECK (inside IN (0, 1)),
    PRIMARY KEY (device, fence)
);
CREATE INDEX fence_state_fence ON fence_state(fence);

CREATE TRIGGER consume_enrollment AFTER INSERT ON devices
BEGIN
    DELETE FROM tokens WHERE digest = NEW.enrollment_digest AND purpose = 'enroll';
    INSERT INTO events(timestamp, kind, detail) VALUES (unixepoch(), 'enrolled', NEW.name);
END;

CREATE TRIGGER record_revocation AFTER UPDATE OF revoked ON devices
WHEN OLD.revoked = 0 AND NEW.revoked = 1
BEGIN
    DELETE FROM fence_state WHERE device = NEW.id;
    INSERT INTO events(timestamp, kind, detail) VALUES (unixepoch(), 'revoked', NEW.name);
END;

CREATE TRIGGER report_summary AFTER INSERT ON reports
BEGIN
    INSERT INTO events(timestamp, kind, detail)
    SELECT NEW.received, json_extract(NEW.data, '$.kind'), name || ' / ' || json_extract(NEW.data, '$.usb')
    FROM devices WHERE id = NEW.device AND json_extract(NEW.data, '$.kind') IN ('activation', 'usb_removed');

    INSERT INTO events(timestamp, kind, detail)
    SELECT NEW.received, CASE candidate.value WHEN 1 THEN 'geofence_enter' ELSE 'geofence_exit' END, device.name || ' / ' || fence.name
    FROM json_each(NEW.fence_candidates) candidate
    JOIN fences fence ON fence.id = candidate.key
    JOIN devices device ON device.id = NEW.device
    JOIN fence_state previous ON previous.device = device.id AND previous.fence = fence.id
    WHERE previous.inside != candidate.value AND (device.fix_at IS NULL OR device.fix_at < NEW.timestamp)
    AND (SELECT notifications FROM settings WHERE id = 1) = 1;

    INSERT INTO fence_state(device, fence, inside)
    SELECT device.id, fence.id, candidate.value
    FROM json_each(NEW.fence_candidates) candidate
    JOIN fences fence ON fence.id = candidate.key
    JOIN devices device ON device.id = NEW.device
    WHERE (device.fix_at IS NULL OR device.fix_at < NEW.timestamp)
    AND (SELECT notifications FROM settings WHERE id = 1) = 1
    ON CONFLICT(device, fence) DO UPDATE SET inside = excluded.inside;

    UPDATE devices SET
        seen = max(seen, NEW.received),
        latest_report = CASE WHEN json_extract(NEW.data, '$.kind') = 'position'
            AND (report_at IS NULL OR report_at < NEW.timestamp) THEN NEW.data ELSE latest_report END,
        report_at = CASE WHEN json_extract(NEW.data, '$.kind') = 'position'
            AND (report_at IS NULL OR report_at < NEW.timestamp) THEN NEW.timestamp ELSE report_at END,
        latest_fix = CASE WHEN json_extract(NEW.data, '$.latitude') IS NOT NULL
            AND (fix_at IS NULL OR fix_at < NEW.timestamp) THEN NEW.data ELSE latest_fix END,
        fix_at = CASE WHEN json_extract(NEW.data, '$.latitude') IS NOT NULL
            AND (fix_at IS NULL OR fix_at < NEW.timestamp) THEN NEW.timestamp ELSE fix_at END
    WHERE id = NEW.device;
END;
