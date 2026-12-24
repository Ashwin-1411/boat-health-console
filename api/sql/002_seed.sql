-- Seed data. Runs after 001_schema.sql.

-- Development users. Passwords are for local demo use only:
--   operator / operator123   (can acknowledge alerts and control faults)
--   viewer   / viewer123     (read only)
-- Only argon2 hashes are stored.
INSERT INTO users (username, password_hash, role) VALUES
    ('operator', '$argon2id$v=19$m=65536,t=3,p=4$RoJYGa9FyRBD68+TXqxoCg$ONlf5cbf2K2qy+iq+k+zNKzEtYB4YExA7o4h8RQJ3+4', 'operator'),
    ('viewer',   '$argon2id$v=19$m=65536,t=3,p=4$nrZBb4t00gj6ILImo013uA$3qeaZSdx0hoKbBv4jNrzyc+8s9SZVThF+FFXUchjA0M', 'viewer');

-- Two resolved past alerts, so the alerts panel is not empty on first run.
-- is_demo = true: the web page shows these with a "demo" tag, so they
-- can never pass for real data.
INSERT INTO alerts (kind, sensor_id, opened_at, resolved_at, acknowledged_at, acknowledged_by, details, is_demo) VALUES
    ('silent', 'gps',
        now() - interval '3 hours',
        now() - interval '3 hours' + interval '12 seconds',
        now() - interval '3 hours' + interval '40 seconds',
        'operator',
        '{"note": "demo data"}', true),
    ('stale_burst', NULL,
        now() - interval '2 hours',
        now() - interval '2 hours' + interval '35 seconds',
        NULL,
        NULL,
        '{"note": "demo data", "count": 660}', true);
