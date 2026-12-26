# Boat health console

A live dashboard for one unmanned boat. For each sensor (gps, battery, imu) it says whether the value is **Live**, **Silent** (nothing arriving), **Frozen** (arriving, but the same value) or **Behind** (arriving late). The one rule: **old data must never look live.** It runs on one laptop, with no internet after the first build.

## Run

```
docker compose up
```

Open http://localhost:8080. The first build needs the internet once; running it does not ([steps to show this](docs/offline-demo.md)). Two demo logins, local use only: `operator` / `operator123` (can start faults and acknowledge alerts) and `viewer` / `viewer123` (read only). A built-in simulator makes the sensors; its fault buttons are on the page.

## Example call

```
curl -s -u viewer:viewer123 http://localhost:8080/sensors
```

One sensor out of three (shortened; the real answer has all three and the `limits` text):

```
{"id":"gps","state":"LIVE","reason":"Fresh data, newest value is 0.9 s old",
 "values":{"lat":13.050311,"lon":80.2799709,"speed_mps":1.54,"heading_deg":350.0},
 "recorded_at":"2026-12-25T07:32:05.616874+00:00","received_at":"2026-12-25T07:32:05.619824+00:00",
 "age_s":0.888,"unchanged_for_s":0.0, ...}
```

## Starting a fault

The fault buttons on the page call this. Operator only:

```
curl -s -X POST -u operator:operator123 -H "Content-Type: application/json" \
  -d '{"fault":"frozen","action":"start","sensor":"imu"}' http://localhost:8080/simulator/faults
```

It answers with every fault that is on: `{"silent":{"gps":false,"battery":false,"imu":false},"frozen":{"gps":false,"battery":false,"imu":true},"link_drop":false}`.

- `fault`: `silent` or `frozen` (both need a `sensor`: `gps`, `battery` or `imu`), or `link_drop` (whole boat, no sensor).
- `action`: `start` or `stop`. Starting one that is on, or stopping one that is off, succeeds and changes nothing.
- The `viewer` login gets `403 forbidden`. Faults change what the boat does and raise real alerts, so only an operator may start them. The server checks the role from the database on every request; hiding the buttons for a viewer is only a convenience.

To try the checks without the simulator, `samples/` has 5 batches (one good, one late burst, three bad), each saying what the API must answer: `docker compose exec api python tools/send_sample.py --all`.

## Results

Measured with `api/tools/measure.py` (`docker compose exec -T api python tools/measure.py`, 45 minutes) on commit `bca08b1`, on the machine below. Raw numbers, every trial and the script's own table: [docs/results.json](docs/results.json). Delays run from the fault being confirmed (the burst: the link being restored) to the alert's `opened_at`, and are rounded **up** to 0.01 s. "Missed" means no alert within the limit plus 10 s (battery frozen: 120 s).

Machine: Lenovo 83HX, AMD Ryzen AI 7 350 (8 cores, 16 threads), 15.8 GB RAM, Windows 11 Home Single Language 10.0.26300, Docker Desktop 29.5.3 (its Linux VM sees 16 CPUs and about 7.6 GB).

| FAULT | SECONDS UNTIL ALERT (median / max) | MISSED | FALSE ALERTS IN 10 MIN |
|---|---|---|---|
| Sensor silent | gps 2.54 / 3.13, imu 1.15 / 1.27, battery 2.74 / 3.23 (20 trials each) | 0 of 60 | 0 |
| Value frozen | gps 4.71 / 5.23, imu 1.15 / 1.28 (20 each); **battery 81.18 / 88.83 (5 trials)** | 0 of 45 | 0 |
| Burst of old readings | 0.13 / 0.31 (10 trials, 30 s drop) | 0 of 10 | 0 |

- The false-alert count is one 10-minute run with no faults: 0 alerts of any kind.
- Several maxima are above the limit they test (silent gps 3.13 s and silent battery 3.23 s against 3 s, silent imu 1.27 s and frozen imu 1.28 s against 1 s, frozen gps 5.23 s against 5 s). The health state is checked every 250 ms and the script polls the API every 0.1 s, so an alert can open up to about a quarter of a second after the limit. This is reported as measured; the limits were not changed.
- Data: 235.43 bytes per row (whole `readings` table with its indexes, 1,045,061 rows), 22.00 rows per second, and `received_at - recorded_at` of 0.07 s at p50, 0.10 s at p95 and 0.13 s at most (rounded up; 13,200 rows in the quiet 10 minutes).
- An earlier complete run, on the commit before `bca08b1`, also had 0 missed and 0 false alerts. Its lag figure was wrong (a simulator clock drift, fixed in `bca08b1`), so that run is not used.

## Which clock each part of the screen uses

Every reading has `recorded_at` (set by the sensor) and `received_at` (set by the API when it arrives).

| Part of the screen | Uses |
|---|---|
| Value age | now minus `recorded_at` |
| Silent check | now minus last `received_at` |
| Behind check | now minus newest `recorded_at` |
| Frozen check | `recorded_at` span over which the value has not changed |
| Chart x-axis | `recorded_at` |
| Late marking on chart | `received_at` minus `recorded_at` |
| Alert opened / acknowledged / resolved | API clock |

The page adds its own elapsed time (`performance.now()`) to the server's age, and shows a "Console disconnected" cover if no update arrives for 2 s.

## One decision and what it cost

Readings that cannot be stored count as not received. If the database is down, the API does not trust readings it could not keep, so every sensor goes Silent rather than Live. The cost: a database restart looks like a short total silence, and the REST API (which needs the database for login) answers 503 meanwhile. More in [docs/decisions.md](docs/decisions.md).

## Tests

```
docker compose --profile test run --rm tests     # API: 105 tests, on a separate throwaway database
docker compose --profile test down
```

Web tests (15) run inside the web image build. Simulator tests (34): `pytest` in `simulator/`.

## AI use

All the code, tests, SQL, Docker files and documents in this repository were written by an AI (Claude, through Claude Code). The owner supplied the specification, directed the work phase by phase, and made the decisions. The AI also ran every check and both measurement runs, at the owner's request. Checks were: automated tests (112 API, 34 simulator, 15 web), a real Chrome run of the page, break-it tests on the running stack, and a fresh clone from GitHub. Mistakes the AI made and later found are listed too. Commits carry no AI trailer, so this section and [docs/ai-usage.md](docs/ai-usage.md) are where it is stated. The file also says what is not recorded: any hand checking by the owner.

## What was cut

- The Playwright test. The page was checked by hand in a real browser (each fault, both roles, API stopped), not by a test in the repo.

## What still fails

The main ones; the full list is in [docs/what-still-fails.md](docs/what-still-fails.md).

- A freeze that starts and ends inside a link drop is reported as a burst only, not as frozen.
- A database outage takes the REST API down, and the sensors look silent.
- Restart of the simulator after a crash is **not verified**. A restart also turns its faults off.
- nginx's own errors (404, 413, 414) are HTML, not the JSON error shape.
- The login lockout can be abused to lock someone out for 60 s.
