-- Schema for the boat health console. Plain SQL, no ORM.
-- Runs once, automatically, when the database volume is first created.

-- One row per sensor reading.
-- recorded_at is set by the sensor, received_at by the API on arrival.
-- The primary key makes a retried batch safe: ON CONFLICT DO NOTHING.
CREATE TABLE readings (
    sensor_id   text        NOT NULL CHECK (sensor_id IN ('gps', 'battery', 'imu')),
    recorded_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    seq         bigint      NOT NULL,
    "values"    jsonb       NOT NULL,
    PRIMARY KEY (sensor_id, recorded_at)
);

-- Used by the retention job, which deletes by age.
CREATE INDEX readings_received_at_idx ON readings (received_at);

CREATE TABLE users (
    id            serial PRIMARY KEY,
    username      text   NOT NULL UNIQUE,
    password_hash text   NOT NULL,
    role          text   NOT NULL CHECK (role IN ('viewer', 'operator'))
);

-- Only a hash of the session token is stored, never the token itself.
CREATE TABLE sessions (
    token_hash text        PRIMARY KEY,
    user_id    integer     NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

-- Alert lifecycle: opened, then resolved by the system.
-- Acknowledged by a person, independently of resolving.
CREATE TABLE alerts (
    id              bigserial   PRIMARY KEY,
    kind            text        NOT NULL CHECK (kind IN ('silent', 'frozen', 'stale_burst')),
    sensor_id       text        CHECK (sensor_id IN ('gps', 'battery', 'imu')),
    opened_at       timestamptz NOT NULL,
    resolved_at     timestamptz,
    acknowledged_at timestamptz,
    acknowledged_by text,
    details         jsonb       NOT NULL DEFAULT '{}',
    is_demo         boolean     NOT NULL DEFAULT false,
    -- silent and frozen belong to one sensor; stale_burst belongs to the whole boat
    CHECK ((kind = 'stale_burst') = (sensor_id IS NULL)),
    -- acknowledged_at and acknowledged_by are set together
    CHECK ((acknowledged_at IS NULL) = (acknowledged_by IS NULL))
);

-- Only one open alert per (kind, sensor). The whole-boat alert has no sensor,
-- so it is mapped to an empty string to take part in the index.
CREATE UNIQUE INDEX alerts_one_open_per_kind_sensor
    ON alerts (kind, COALESCE(sensor_id, ''))
    WHERE resolved_at IS NULL;

-- Append-only record of who did what.
CREATE TABLE audit_log (
    id      bigserial   PRIMARY KEY,
    at      timestamptz NOT NULL DEFAULT now(),
    actor   text        NOT NULL,
    action  text        NOT NULL,
    target  text,
    outcome text        NOT NULL,
    details jsonb       NOT NULL DEFAULT '{}'
);

CREATE FUNCTION audit_log_reject_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: % is not allowed', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER audit_log_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_reject_change();

CREATE TRIGGER audit_log_no_truncate
    BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_reject_change();
