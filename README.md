# Boat health console

A live dashboard for one unmanned boat that can tell a healthy sensor from one that is silent, frozen or behind. It runs on one laptop with no internet.

The one rule: **old data must never look live.**

Status: work in progress. The full README (how it works, how to test it, measured results) will be written as the project is completed.

## Run

```
docker compose up
```

Then open http://localhost:8080. The first build needs the internet once (for `pip` and `npm`); running it does not.

Demo accounts (local use only): `operator` / `operator123` can acknowledge alerts and start faults, `viewer` / `viewer123` is read only.

## Test

```
docker compose --profile test run --rm tests      # API tests, against a separate throwaway PostgreSQL
docker compose --profile test down                # afterwards, to stop that test database
```

The web page tests (`npm test`) run inside the web image build, so a broken rule fails `docker compose build web`. The simulator tests run with `pytest` in `simulator/`.

## What still fails

Found by breaking the running system on purpose (phase 6). Things that were fixed are in the git log, not here. These were seen or checked, and left alone on purpose.

- **A frozen stretch that starts and ends inside an outage is not reported as frozen.** If a sensor freezes during a link drop and unfreezes before the link returns, the late burst is reported but no "frozen" alert is, because by the time the data arrives the newest value is changing again.
- **A database outage takes the REST API down with it, and the sensors look silent.** Login needs the database, so `/sensors` and friends answer 503. Readings that cannot be stored are treated as not received, so every sensor goes Silent. The live page keeps updating and says so. After the database returns the alerts are written, with the times the problems began.
- **After a simulator restart its faults are off.** The simulator keeps fault state in memory. Also, `docker kill` counts as a manual stop, so Docker does not restart that container. I could not make the simulator crash on its own, so restart-after-a-crash is **not verified**.
- **A link drop longer than the 2 hour queue cap loses the oldest readings.** I tried 5 seconds and 2 minutes (nothing lost, drained in about 15 s), not 2 hours.
- **Errors that come from nginx are HTML, not the standard JSON shape:** 404 for a made-up file, 413 above 1 MB, 414, and 502/504 while the API is down. The page handles them; a script calling port 8080 would see HTML.
- **`/docs` and `/openapi.json` are open without a login on port 8000** (bound to 127.0.0.1). They list the routes. Not on port 8080.
- **The login lockout can be abused.** Someone who knows a username can keep it locked, and someone who invents a new username each time gets one guess per name, each writing an audit row. The lockout counts are in memory and reset when the API restarts.
- **If the computer's clock is stepped forward, the "Console disconnected" cover overstates how old the values are.** This happened once while testing. It errs toward "older", on purpose.
- **The session cookie is not marked `Secure`,** because the console runs over plain http on localhost.
- **A reload while the database is down shows "Loading…" for a few seconds,** then "cannot say who you are, retrying". It does not log you out.
- **No unit test for the IMU min/max history SQL.** It was only checked against the running system.
