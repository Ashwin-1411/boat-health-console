# Decisions

One short entry per real decision, with what it cost.

## Phase 1

**Pinned images and a full lockfile for the API.**
Base images use exact tags (`postgres:16.6-alpine`, `python:3.12.8-slim`, `nginxinc/nginx-unprivileged:1.27.3-alpine`), and `api/requirements.txt` pins indirect dependencies too.
Cost: updates are manual.

**`GET /health` returns 503 when the database is down.**
The compose healthcheck uses it, so the API shows as unhealthy when it cannot reach the database, instead of reporting a false "ok".
Cost: if the database goes down later, the API container is marked unhealthy, although it still serves requests.

**Database pool is created on first use, not at startup.**
The API can start and report the database problem on `/health` instead of crashing.
Cost: the first request after a database outage pays the connection time (2 s limit).

**Unprivileged nginx on port 8080 inside the container.**
Runs as non-root with no extra setup. Published as `127.0.0.1:8080`.
Cost: the container port is 8080, not 80.

**Web page uses a separate `app.js`, not an inline script.**
The Content-Security-Policy from the spec blocks inline scripts.
Cost: one more file to serve.

**Demo passwords are in the seed SQL (as argon2 hashes).**
Required so a fresh clone works with no manual steps. Users: `operator` and `viewer`. These are for local demo use only.
Cost: the passwords are fixed and public in the repo, so this must never be exposed beyond the laptop.

**Schema checks at database level.**
Sensor ids, alert kinds, roles, "one open alert per kind and sensor", and "`stale_burst` has no sensor" are enforced by the database, not only by code.
Cost: a wrong insert fails with a database error that the API must translate.

## Phase 2

**Signals are pure functions of (seed, sensor, tick).**
The GPS track is a slow circle with a drifting radius, and the battery drain is written as a closed-form integral, so any tick can be computed alone. Random noise comes from a generator seeded with the text `seed:sensor:tick`.
Cost: the boat circles instead of travelling a realistic route.

**Ingest body is `{"readings": [{sensor, recorded_at, seq, values}]}`.**
One extra key is not allowed. `seq` is the sensor's own tick number. `received_at` is one API timestamp per batch.
Cost: the readings in a batch share a `received_at`, so lag is accurate to the batch, not to the reading.

**Hand-written validation, not pydantic models.**
It reports every problem with its index and field, and it is a pure function that is easy to test.
Cost: more lines than a model class.

**Sender: 4xx drops the batch, 5xx and network errors retry.**
Retrying an invalid batch forever would block everything behind it. Dropped batches are counted and logged.
Cost: a wrong device key loses data until fixed (it is logged loudly).

**API calls the simulator with `urllib` in a thread.**
`httpx` is not on the API's dependency list, so I did not add it.
Cost: a blocking call per fault request (3 s timeout), fine at this volume.

**Fault validation lives in the simulator, the API only passes through.**
One copy of the rules. The API returns the simulator's answer unchanged.
Cost: the API cannot refuse a bad fault body before the simulator sees it.

**Fault control port is 9000, not published.**
Only the compose network reaches it, so a dropped link can still be told to recover.

**Samples carry an `anchor` time and an `expect` block.**
`send_sample.py` shifts every time by `now - anchor`, so ages stay true. Sample readings are real rows and mix with simulator data.

## Phase 3

**A reading that is not newer than the newest seen is ignored by the health state (but still stored).**
Duplicates, out-of-order readings and old bursts cannot replace a newer value, reset its age, end a silence or count towards frozen. One rule covers all of those.
Cost: if the API restarts and an old reading is the first to arrive, it counts; the state rebuilds from what arrives next.

**The frozen span is measured in `recorded_at`, from the first reading with the value to the newest reading.**
This is what the spec table says. It means the span can lag "now" by up to the age of the newest reading (under 2 s, or it would be BEHIND).
Cost: a test (`test_1_frozen_span_is_measured_in_recorded_time...`) exists only because a version that measured to "now" passed every other test.

**Silent uses the monotonic clock, behind and age use the wall clock.**
Silent is "time since we last heard", so a system clock change cannot cause it. Behind compares with `recorded_at`, which is the sensor's wall clock, so it has to use the wall clock.
Cost: two clocks are passed into every check.

**A gps or battery that stops goes LIVE, then BEHIND, then SILENT.**
Their silent limit (3 s) is longer than the behind limit (2 s), so BEHIND appears first. Only imu (silent limit 1 s) goes straight to SILENT. BEHIND opens no alert by itself.
Cost: none, but a reviewer may ask why gps shows BEHIND first.

**Sensors with no data yet put their alerts "on hold", not "gone".**
After an API restart every sensor is NO_DATA for up to 10 s. Without this, an alert that was open before the restart would be resolved and then re-opened.
Cost: one more set (`hold`) passed to the alert tracker.

**Alert changes are confirmed after the database write.**
The tracker asks for an open or resolve until the write succeeds, so a database outage is retried on the next 250 ms cycle without extra code.
Cost: a changed alert is delayed while the database is down. Health checking carries on.

**`monitor.py` and `alert_store.py` are extra files.**
The layout in CLAUDE.md did not list them. `monitor.py` is the impure shell (clocks, loop). `alert_store.py` holds the SQL, so tests can use an in-memory store with the same four methods.

**IMU history is aggregated in SQL, 300 buckets at most.**
Never sends 12,000 raw points. Buckets with no data are missing, so the chart shows a gap.
Cost: the bucket start is the first reading in it, not a fixed grid time.

**Phase 3 endpoints are open (no login) until phase 4.**
Each carries a `TODO(phase 4)` comment.

## Phase 4: security and streaming

**One new dependency: `websockets`.**
uvicorn cannot serve a WebSocket without it, and `WS /live` is required. CLAUDE.md lists argon2-cffi but not this. Pinned at 17.4. It is also what the tests use as a WebSocket client.
Cost: one more package in the image. To remove it, swap in `wsproto` and change uvicorn's `--ws`.

**Auth: the first credential present is the only one used.**
Order: Bearer, Basic, cookie. A bad Bearer token with a good cookie is still 401, so a client cannot be "rescued" into a login by a stray cookie.
Cost: a browser that sends both a cookie and an old Bearer header must drop one.

**Role is read from the database on every request; the session stores only the user.**
Changing a user's role takes effect at once. Nothing the client sends can name a role (tested with headers, cookie, body and query).
Cost: one small query per request.

**Cookie requests that change data also need a same-host Origin.**
SameSite=Strict already stops other sites. This second lock covers old browsers. Bearer and Basic are not affected, because a browser does not send those on its own.

**Cookie is not marked `Secure`.**
The console runs over plain http on localhost, and a Secure cookie would not be sent in some browsers. Behind real TLS this must be switched on.

**Failed logins lock the username: 5 wrong passwords in 60 s, then 429.**
Found by attack: 200 guesses in 6 s were all answered. Attempts are counted before the password is checked, and given back on success; counting after let parallel guesses through.
Cost: someone who knows a username can keep that user locked out. Unknown names are locked the same way, so the answer does not reveal which names exist. Only 2 argon2 checks (64 MiB each) run at once.
Not covered: an attacker who invents a new name each time still gets one free guess per name, and each writes an audit row. At 2 argon2 checks at a time that is a few rows a second at most.

**Refused attempts (403) are audited. Missing logins (401) are not.**
CLAUDE.md asks for 403s. Auditing every 401 would let anyone fill the log.

**A 409 on acknowledge writes no audit row.**
Test 9 asks for exactly one audit row for two clicks. The 409 changes nothing, so there is nothing to record.

**WS /live: one snapshot built per 250 ms and shared; each client has a one-slot buffer.**
The snapshot is built once, not once per client, so more clients cost almost nothing. A slow client skips snapshots. At most 20 clients.
Alerts and faults have 0.2 s to answer; if they do not, that field is `null` in the snapshot. `null` means "could not tell", never "none", so the page can say so.
The session is re-checked about once a second, so the socket closes within about a second of a logout.

**Fault requests are audited as `fault_start` / `fault_stop` with target `silent:gps`.**
The API reads the body only for the audit text, and passes it on unchanged. A refused viewer attempt is audited as plain `fault`, because the body of a refused request is not trusted.

## Phase 5: the web page

**React, TypeScript and Vite, built in a Docker stage; nginx serves only the built files.**
CLAUDE.md lists them. Versions pinned exactly, `package-lock.json` committed. The build needs the internet once; the running page loads nothing from outside (the CSP enforces it). `npm test` runs inside the build, so a broken rule fails the image build.
`@types/node` was added as a dev dependency only for the test files' types.

**Age on the page = the age the server reported + time passed here. Never browser clock against server clock.**
The page also stops saying "Live" by itself when the age it would show passes the stricter of the BEHIND and silent limits (imu: 1 s, gps and battery: 2 s), even if the last snapshot said LIVE. Found in the browser: with the api stopped the imu card said "Live" at 2.0 s old, because only the BEHIND limit (2 s) was checked.

**The "time passed here" is the larger of performance.now() and the wall clock.**
performance.now() can stop while a laptop sleeps; then the cover could say "2 s old" for data an hour old, which is the dangerous direction. Using the larger of the two errs toward "older".
Cost: if the computer's clock is stepped forward, the cover says too many seconds. It happened once while testing (the cover jumped from 8.6 s to 8 min 43 s). The number is wrong but the page is still telling you not to trust the values.

**Charts: right edge is "now" in server time, history polled every second.**
A sensor that stops leaves a growing empty stretch at the right, so the chart can never look frozen-but-fine. A chart that has not refreshed for 3 s is greyed and says so.
Cost: three history requests a second. The history endpoint is cheap, and `/live` stays a small snapshot with no raw IMU.

**Unknown is shown as unknown.**
If the snapshot has `alerts: null` the page says open alerts cannot be read, not "no open alerts". `faults: null` greys the fault buttons and says the status is unknown.

**The dashboard is `inert` and greyed under the cover, so a stale acknowledge button cannot be clicked.**

**Simulator: restart the time schedule after a sleep.** (not web, found while testing the web)
After the laptop slept, the Docker VM's monotonic clock stopped, so every reading was stamped hours old and the page showed BEHIND for good. The console was right to say so, but it made the demo unusable until a restart. The producer now re-anchors when its schedule is 5 s behind the wall clock.

## Phase 6: breaking it

**Readings that cannot be stored count as not received.**
Ingest stores first, then updates the health state. During a database outage nothing is stored, so every sensor goes Silent. The alternative (trust readings that were not saved) was rejected: the console should not say Live about data it could not keep. Cost: a database restart looks like a short total silence, and REST needs the database for login.

**An alert that was needed but never written is written late, already resolved.**
Cost: its resolved_at is when the database answered, not when the condition ended (the two are the same in a database outage, because ingest also fails then).

**1 MB body cap in the API itself, not only in nginx.** Port 8000 is published too. Cost: a client mid-upload may see a connection reset instead of the 413 text.

**Known gaps are listed in the README under "What still fails", not fixed.**

## Retention

**Delete by `received_at`, one statement, every 10 minutes.**
A late burst has an old `recorded_at` but was only just received; going by `recorded_at` would delete it at once. Cost: after a long link drop, readings can be kept slightly longer than 24 h of sensor time. A database error is logged and the next run tries again, so a short outage costs one missed clean-up.

## Simulator pacing

**The simulator paces its ticks on the wall clock, not on the monotonic clock.**
A full measurement run showed received_at - recorded_at falling by about 0.36 s an hour (median -3.3 s after 9 hours): the monotonic clock in the Docker VM and the wall clock slowly drift apart, and recorded_at is stamped from the wall clock. At that rate the API would start refusing readings (more than 5 s in the future) after about 14 hours. Cost: if the wall clock is stepped, ticks bunch up or stretch for that moment; a step of more than 5 s in either direction restarts the schedule.
