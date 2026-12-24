# Boat health console (RSKD Labs intern task FS-3)

This file is the spec. Read it fully before writing code. If something here conflicts with a prompt, ask.

## Goal

A live dashboard for one unmanned boat that can tell a healthy sensor from one that is silent, frozen or behind. It runs entirely on one laptop (CPU only, 8 GB RAM) with no internet.

The one rule that beats all others: **old data must never look live.**

Hard deadline: Saturday 26 December 2026, 23:59 IST. Target: feature complete Friday night.

## How to work in this repo

- Work one phase at a time, only the phase I ask for. Stop at the end of each phase and wait.
- Commit in small steps as the work is really done, using `type(scope): what changed`. Never backdate commits, rewrite history or squash. Do not remove AI co-author trailers.
- Push after every phase. The repo stays private until submission.
- Before each commit, run the tests that exist. Never commit something that breaks `docker compose up`.
- At the end of each phase give me: what was built, how I can check it by hand, and a 5-line explanation of the trickiest part. I must be able to explain and change every part live in a review call, so prefer plain code over clever code.
- Few dependencies. Ask before adding one that is not listed below. Pin exact versions and commit lockfiles.
- Never invent a measurement. Results in the README come only from a script run on my machine. If a number is poor, report it.
- Never put in the repo: the submission form link, emails, the task PDF, or anything from a past internship.
- Keep `docs/ai-usage.md` up to date: which parts AI wrote, and how each was checked.
- Keep `docs/decisions.md` up to date: one short entry per real decision, with what it cost.

## Stack

| Part | Choice | Why |
|---|---|---|
| API | Python 3.12, FastAPI, uvicorn (one worker), asyncpg, argon2-cffi | Health state lives in one process, so one worker is required |
| Database | PostgreSQL 16, plain SQL files, no ORM | Required by the brief; easy to explain |
| Simulator | Python, separate container, httpx, small FastAPI control server | Can fail independently of the API |
| Web | React, TypeScript, Vite, plain CSS, hand-written SVG charts | Nothing loaded from outside |
| Serving | nginx container: static files, plus proxy to the API | One origin, so cookies and WebSocket work simply |
| Tests | pytest, one Playwright smoke test if time allows | |

## Layout

```
docker-compose.yml   .env.example   .gitattributes (*.sh and *.sql eol=lf)   README.md
api/app/       main.py config.py db.py auth.py ingest.py health.py alerts.py live.py routes_*.py
api/sql/       001_schema.sql 002_seed.sql
api/tools/     measure.py  send_sample.py
api/tests/
simulator/     model.py (seeded signals)  faults.py  sender.py  main.py
web/src/
samples/       good.json late_burst.json bad_value.json bad_sensor.json future_time.json
docs/          decisions.md ai-usage.md
```

`health.py` must be pure: no database, no network, no direct clock calls. Time is passed in. That is what makes the rules testable.

## Docker

- Services: `db`, `api`, `simulator`, `web`. `docker compose up` on a fresh clone must work with no `.env` and no manual steps. Development defaults live in compose; `.env.example` documents them.
- Healthchecks: `api` waits for `db` healthy; `simulator` and `web` wait for `api` healthy.
- Publish web on `localhost:8080` and API on `localhost:8000`, bound to 127.0.0.1. Do not publish `db` or `simulator`.
- nginx proxies `/sensors /alerts /simulator /auth /audit /health /live /ingest` to the API, with WebSocket upgrade and `Host $http_host`. The web app uses no client-side routes, so paths cannot clash.
- All services run as non-root where practical, with `restart: unless-stopped`.
- After the first build, `docker compose up` (without `--build`) must work with the internet off.

## Simulator

Seeded (`SIM_SEED=42`). Signal values depend only on the seed and the tick number, never on the wall clock. A test must show that two runs with the same seed give identical values.

| Sensor | Rate | Signal | Resolution |
|---|---|---|---|
| `gps` | 1/s | Track moving at about 1.5 m/s with gentle turns, noise sigma about 0.8 m; fields lat, lon, speed_mps, heading_deg | lat/lon 7 decimals |
| `battery` | 1/s | Drains 0.2 %/min times a load factor that wanders between 0.7 and 1.3; field `soc_pct` only decides freezing, `voltage` is derived from it | soc 0.1 % |
| `imu` | 20/s | ax ay az (g), gx gy gz (deg/s); noise sigma about 0.02 plus slow wave motion | 0.001 |

When the battery reaches 20 %, restart it at 100 % and log a simulated battery swap. (This is hours away in practice.)

**Sender.** One FIFO queue. Every 100 ms, POST up to 20 of the oldest readings as one batch to `/ingest`. If the POST fails, keep the batch and retry. The queue is capped (2 hours of readings); on overflow drop the oldest and count it.

**Faults**, controlled over a separate HTTP port that only the internal network can reach, so a "dropped" data link can still be told to recover:

- `silent` (one sensor): readings are not produced.
- `frozen` (one sensor): the last good value repeats, **with fresh timestamps**. This is why it looks healthy.
- `link_drop` (whole boat): sending stops, readings keep queueing. On stop, the queue drains oldest first at 200 readings/s with live readings queued behind it.

Starting a fault that is already on, or stopping one that is off, succeeds and changes nothing.

## Two clocks

Every reading stores `recorded_at` (set by the sensor) and `received_at` (set by the API on arrival).

| Part of the screen | Uses |
|---|---|
| Value age | now minus `recorded_at` |
| Silent check | now minus last `received_at` |
| Behind check | now minus newest `recorded_at` |
| Frozen check | `recorded_at` span over which the value has not changed |
| History chart x-axis | `recorded_at` |
| Late marking on chart | `received_at` minus `recorded_at` |
| Alert opened, acknowledged, resolved times | API clock |

## Health rules (`health.py`)

Checked every 250 ms. First match wins, in this order:

1. `NO_DATA`: nothing ever received. Becomes silent after a 10 s start-up grace.
2. `SILENT`: now minus last `received_at` is over the silent limit.
3. `BEHIND`: data is arriving, but now minus newest `recorded_at` is over 2 s.
4. `FROZEN`: fresh data is arriving, but the value has not changed for the frozen limit.
5. `LIVE`.

| Sensor | Silent limit | Frozen limit | Reason for the frozen limit |
|---|---|---|---|
| gps | 3 s | 5 s | Receiver noise moves the last digits every second, even when the boat is still |
| battery | 3 s | 90 s | At 0.1 % resolution the reading normally stays the same for 23 to 43 s. A steady battery is fine; 90 s is about twice the longest normal gap |
| imu | 1 s | 1 s | It always jitters. Twenty identical samples in a row do not happen by chance |

Limits live in one config table with the reason next to each value. The frozen check compares the full set of values for gps and imu, and `soc_pct` for battery.

Rules that are easy to get wrong:

- "Latest value" means newest `recorded_at`, **not** last received. A burst reading must never replace a newer value or reset its age.
- Readings no newer than the newest seen are stored (if not duplicates) but do not touch the health state.
- A duplicate delivery must not count towards frozen.
- Use a monotonic clock for elapsed time inside the API where possible.
- Clear an alert only after its condition has been absent for 2 s, so it does not flap.

A prototype of these exact limits gave 0 false alerts in thirty simulated 10-minute runs and no misses in 40 trials per fault and sensor. Typical delays: silent gps/battery about 2.7 s, silent imu about 1.2 s, frozen gps about 4.5 s, frozen imu about 1.1 s, frozen battery 53 to 90 s. Use this to sanity-check the build. **Do not copy these numbers into the README**; those must come from the real system.

## Alerts

Kinds: `silent`, `frozen` (per sensor) and `stale_burst` (whole boat).

`stale_burst`: opens when 3 or more readings with lag (`received_at` minus `recorded_at`) over 2 s arrive within 5 s. While open, it tracks the count and the time span covered, for example "660 old readings covering 14:02:10 to 14:02:40". It resolves once none has arrived for 3 s.

A `link_drop` therefore gives three `silent` alerts, then one `stale_burst` on recovery. That is intended. The web page also shows a "All sensors silent: link probably down" banner. Do not merge the alerts; the honest answer to scaling question 3 depends on it.

Lifecycle: opened, then resolved by the system; acknowledged by a person, independently. Acknowledging does not resolve. A resolved alert can still be acknowledged. A partial unique index allows only one open alert per (kind, sensor). On API restart, reload open alerts from the database.

## Database

- `readings(sensor_id, recorded_at, received_at, seq, values jsonb)`, primary key `(sensor_id, recorded_at)`, insert with `ON CONFLICT DO NOTHING`. This makes retries safe.
- `alerts(id, kind, sensor_id null, opened_at, resolved_at, acknowledged_at, acknowledged_by, details jsonb, is_demo)`
- `users(id, username, password_hash, role)`, role checked as `viewer` or `operator`
- `sessions(token_hash, user_id, expires_at)`
- `audit_log(id, at, actor, action, target, outcome, details)`. A trigger rejects UPDATE and DELETE.
- Retention: delete readings older than `RETENTION_HOURS` (24) every 10 minutes.
- Seed: both users, plus two resolved past alerts with `is_demo = true`, shown with a "demo" tag. Demo data must never pass for real data.

## API

Errors always have the shape `{"error": {"code": "...", "message": "plain sentence", "details": [...]}}`, including validation errors and 404s. No stack traces.

| Route | Access | Notes |
|---|---|---|
| `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | login public | Sets an HttpOnly, SameSite=Strict cookie and also returns the token |
| `GET /sensors` | any login | Per sensor: id, state, reason, values, unit info, recorded_at, received_at, age_s, unchanged_for_s, limits |
| `GET /sensors/{id}/history?seconds=60` | any login | Max 600. IMU reduced to min/max buckets. Each point marked late or not |
| `GET /alerts?status=open\|past\|all` | any login | Default all, newest first |
| `POST /alerts/{id}/acknowledge` | **operator** | Viewer 403, unknown id 404, already done 409 naming who and when |
| `POST /simulator/faults` | **operator** | Body below |
| `GET /simulator/faults` | any login | Which faults are on |
| `GET /audit` | **operator** | Newest first |
| `POST /ingest` | `X-Device-Key` header | Batch of 1 to 500 readings |
| `GET /health` | public | Includes database status |
| `WS /live` | any login | Below |

Fault body: `{"fault": "silent" | "frozen" | "link_drop", "action": "start" | "stop", "sensor": "gps" | "battery" | "imu"}`. `sensor` is required for silent and frozen, and rejected for link_drop.

**Auth.** Accept the session cookie, `Authorization: Bearer`, or HTTP Basic, so a reviewer can run `curl -u operator:... localhost:8000/sensors`. A 401 message says how to log in, and must not send `WWW-Authenticate: Basic` (it causes a browser pop-up). Read the role from the database on each request, never from the client. Hash passwords with argon2 and store only a hash of session tokens. Compare the device key in constant time.

**Acknowledge** is one transaction: `UPDATE ... WHERE id = $1 AND acknowledged_at IS NULL RETURNING`, plus the audit row. Two operators clicking together give one 200 and one 409.

**Audit** records logins (good and failed), acknowledgements, refused attempts (403) and fault start/stop.

**Ingest validation.** Reject unknown sensors, missing or extra fields, NaN/Infinity, out-of-range values (lat, lon, soc 0-100), timestamps without a zone, and `recorded_at` more than 5 s in the future. A batch with any bad reading is rejected whole with 422, naming the index and field. If the database is down, return 503 so the simulator keeps its queue.

**WS /live.** Authenticate on connect and check that Origin, if present, matches the host. Send a full snapshot (sensors, open alerts, active faults, server time) four times a second, even when nothing changed, so silence means a broken connection. Each client has a one-slot buffer: a slow client skips snapshots and never builds a queue. Raw IMU readings are never streamed. Close the socket when the session ends.

## Web page

The question it answers at a glance: *can I trust this number?*

- One card per sensor: big state label with icon and word (never colour alone), value, age ticking up, a one-line reason ("Same value for 6.2 s; this sensor should always jitter"), and a 60 s chart.
- Untrusted values are visibly different: greyed, struck through or marked "last known, 12 s old". Never the same style as live.
- For battery, show "unchanged for 41 s of 90 s allowed" so a reviewer testing the 90 s limit can see that it is working.
- Charts: x-axis is `recorded_at`. Leave gaps as gaps, never join across them. Draw late readings in a different style.
- **The page can go stale too.** Work out age as the age in the snapshot plus time elapsed locally on `performance.now()`, never by comparing browser and server clocks. If no snapshot arrives for 2 s, cover the page with "Console disconnected. Values are N s old", grey everything, and reconnect with backoff.
- Alerts panel: open first, then past, with acknowledge buttons and who acknowledged.
- Fault buttons: start/stop for each fault and sensor, showing which are on.
- Viewers see acknowledge and fault controls disabled, with the reason. The server still enforces it.
- Audit panel for operators.
- System fonts, inline SVG icons, keyboard usable, good contrast.
- nginx sends `Content-Security-Policy: default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'`. This makes the browser itself block anything loaded from outside.

## Tests that must exist

Health rules, with a fake clock:
1. Steady battery for 60 s stays LIVE; frozen for 90 s becomes FROZEN.
2. Steady IMU for 1 s becomes FROZEN.
3. Silent after the limit, for each sensor.
4. A burst of old readings never makes the state LIVE and never replaces a newer value.
5. Duplicates and out-of-order readings do not cause FROZEN.
6. 10 simulated minutes of normal data from the real simulator model give zero alerts.

API, against a real PostgreSQL:
7. Viewer acknowledge gives 403, alert unchanged, refusal in the audit log.
8. No login gives 401; a client-sent role field or header changes nothing.
9. Two acknowledgements at once give one 200 and one 409, with one audit row.
10. The same batch sent twice stores one copy.
11. Every file in `samples/` gives the documented result.
12. WebSocket refuses missing login and foreign Origin.
13. audit_log rejects UPDATE and DELETE.

Tests run with one command: `docker compose --profile test run --rm tests`. They must use a separate test database, never the demo one.

## Measuring (`api/tools/measure.py`)

Runs inside the api container against the real running system, through the public API.

- Delay for silent and frozen: from the fault start being confirmed to the alert's `opened_at`.
- Delay for burst: from the link being restored to `opened_at`. Use a 30 s drop.
- Trials: 20 each for silent and frozen on gps and imu, 20 for silent battery, 5 for frozen battery (each takes up to 90 s), 10 for link_drop. Random wait before each start. Wait for recovery between trials.
- Missed: no alert within the limit plus 10 s (battery frozen: 120 s).
- False alerts: a 10-minute run with no faults, counting every alert opened.
- Also measure bytes per row from `pg_total_relation_size('readings') / count(*)`, rows per second, and p50/p95 of `received_at - recorded_at`. The scaling answers need these.
- Print progress, write `results.json`, and print the README table with exactly these columns: `FAULT | SECONDS UNTIL ALERT | MISSED | FALSE ALERTS IN 10 MIN`, rows `Sensor silent`, `Value frozen`, `Burst of old readings`. Give median and max. Show battery frozen separately inside its row so it is not hidden by an average.

## If time runs short, cut in this order

1. Playwright test. 2. Audit panel in the UI (keep the log and endpoint). 3. Chart min/max buckets. 4. Retention job.

Never cut: the health rules, server-side roles, the audit log, offline running, the fresh-clone start, the measurements.
