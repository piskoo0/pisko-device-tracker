CREATE TRIGGER record_fence_creation AFTER INSERT ON fences
BEGIN
    INSERT INTO events(timestamp, kind, detail) VALUES (unixepoch(), 'geofence_added', NEW.name);
END;
CREATE TRIGGER record_fence_removal AFTER DELETE ON fences
BEGIN
    INSERT INTO events(timestamp, kind, detail) VALUES (unixepoch(), 'geofence_removed', OLD.id);
END;
