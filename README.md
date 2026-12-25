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

**Not measured yet.** The table is filled in only from `api/tools/measure.py` run on the machine below (`docker compose exec -T api python tools/measure.py`, about 45 minutes). Nothing here is estimated.

Machine: Lenovo 83HX, AMD Ryzen AI 7 350 (8 cores, 16 threads), 15.8 GB RAM, Windows 11 Home Single Language 10.0.26300, Docker Desktop 29.5.3 (its Linux VM sees 16 CPUs and about 7.6 GB).

| FAULT | SECONDS UNTIL ALERT | MISSED | FALSE ALERTS IN 10 MIN |
|---|---|---|---|
| Sensor silent | to be measured | to be measured | to be measured |
| Value frozen | to be measured | to be measured | to be measured |
| Burst of old readings | to be measured | to be measured | to be measured |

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

## What was cut

- The Playwright test. The page was checked by hand in a real browser (each fault, both roles, API stopped), not by a test in the repo.

## What still fails

The main ones; the full list is in [docs/what-still-fails.md](docs/what-still-fails.md).

- A freeze that starts and ends inside a link drop is reported as a burst only, not as frozen.
- A database outage takes the REST API down, and the sensors look silent.
- Restart of the simulator after a crash is **not verified**. A restart also turns its faults off.
- nginx's own errors (404, 413, 414) are HTML, not the JSON error shape.
- The login lockout can be abused to lock someone out for 60 s.
