#!/usr/bin/env python3
"""Measure the running system, through its public API, and write results.json.

Run it inside the api container, against the real running stack:

    docker compose exec -T api python tools/measure.py            # the full run
    docker compose exec -T api python tools/measure.py --trials 2 --quiet-seconds 30   # a short proof run
    docker compose cp api:/tmp/results.json .                      # take the results out

What it measures
  - delay for silent and frozen: from the fault start being confirmed (the POST answered)
    to the alert's opened_at. Both are API-clock times; this script runs on the same machine.
  - delay for burst: from the link being restored to the alert's opened_at (30 s drop).
  - missed: no alert within the limit plus 10 s (frozen battery: 120 s).
  - false alerts: a run with no faults, counting every alert opened.
  - bytes per row, rows per second, and p50/p95 of received_at - recorded_at.

Only the Python standard library, plus asyncpg (already in the image) for the three database
size/latency queries, which the public API cannot answer.

Rounding: nothing is rounded in our favour. Delays are rounded UP to 2 decimals.
"""

import argparse
import asyncio
import json
import math
import os
import random
import signal
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

BASE = os.environ.get("MEASURE_API", "http://127.0.0.1:8000")
OUT = "/tmp/results.json"

# (trials as in CLAUDE.md, limit in seconds before a trial counts as missed)
PLAN = [
    # name,            fault,     sensor,    alert kind, trials, missed after (s)
    ("silent gps",      "silent",  "gps",     "silent",   20, 3 + 10),
    ("silent imu",      "silent",  "imu",     "silent",   20, 1 + 10),
    ("silent battery",  "silent",  "battery", "silent",   20, 3 + 10),
    ("frozen gps",      "frozen",  "gps",     "frozen",   20, 5 + 10),
    ("frozen imu",      "frozen",  "imu",     "frozen",   20, 1 + 10),
    ("frozen battery",  "frozen",  "battery", "frozen",    5, 120),
    ("burst",           "link_drop", None,    "stale_burst", 10, 2 + 10),
]
DROP_SECONDS = 30
RANDOM_WAIT = (1.0, 6.0)      # seconds before each fault starts, so the timing relative to the readings varies
POLL_S = 0.1
SETTLE_TIMEOUT_S = 180


# ---------- talking to the API ----------

class Api:
    def __init__(self):
        self.token = None

    def call(self, method, path, body=None):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"null")

    def login(self):
        # One login, then a Bearer token. Logging in with Basic on every poll would run argon2
        # (64 MiB) ten times a second and disturb the very thing being measured.
        status, body = self.call("POST", "/auth/login", {"username": "operator", "password": "operator123"})
        if status != 200:
            sys.exit(f"cannot log in as the demo operator: {status} {body}")
        self.token = body["token"]

    def fault(self, fault, action, sensor=None):
        body = {"fault": fault, "action": action}
        if sensor:
            body["sensor"] = sensor
        status, payload = self.call("POST", "/simulator/faults", body)
        confirmed = datetime.now(timezone.utc)     # the answer is in: the fault change is confirmed
        if status != 200:
            sys.exit(f"fault {body} was refused: {status} {payload}")
        return confirmed

    def alerts(self, status):
        code, body = self.call("GET", f"/alerts?status={status}")
        if code != 200:
            raise RuntimeError(f"/alerts answered {code}")
        return [a for a in body["alerts"] if not a["is_demo"]]

    def states(self):
        code, body = self.call("GET", "/sensors")
        if code != 200:
            raise RuntimeError(f"/sensors answered {code}")
        return {s["id"]: s["state"] for s in body["sensors"]}


def parse(iso):
    return datetime.fromisoformat(iso)


def say(*parts):
    print(f"[{time.strftime('%H:%M:%S')}]", *parts, flush=True)


# ---------- keeping the system in a known state ----------

def stop_everything(api):
    for fault, sensors in (("silent", ("gps", "battery", "imu")), ("frozen", ("gps", "battery", "imu"))):
        for sensor in sensors:
            api.fault(fault, "stop", sensor)
    api.fault("link_drop", "stop")


def settle(api, label=""):
    """Wait until every sensor is LIVE and no real alert is open, 3 checks in a row (about 3 s)."""
    deadline = time.monotonic() + SETTLE_TIMEOUT_S
    good = 0
    while time.monotonic() < deadline:
        try:
            calm = all(s == "LIVE" for s in api.states().values()) and not api.alerts("open")
        except RuntimeError:
            calm = False
        good = good + 1 if calm else 0
        if good >= 30:
            return True
        time.sleep(POLL_S)
    say(f"WARNING: the system did not settle within {SETTLE_TIMEOUT_S} s {label}")
    return False


# ---------- one trial ----------

def wait_for_alert(api, kind, sensor, after, give_up_at):
    """The first alert of this kind (and sensor) opened after `after`. None if time runs out."""
    while time.monotonic() < give_up_at:
        for alert in api.alerts("open") + api.alerts("past")[:5]:
            if alert["kind"] == kind and alert["sensor"] == sensor and parse(alert["opened_at"]) >= after:
                return parse(alert["opened_at"])
        time.sleep(POLL_S)
    return None


def trial(api, rng, fault, sensor, kind, missed_after):
    time.sleep(rng.uniform(*RANDOM_WAIT))
    if fault == "link_drop":
        started = api.fault("link_drop", "start")
        time.sleep(DROP_SECONDS)
        restored = api.fault("link_drop", "stop")
        opened = wait_for_alert(api, kind, None, started, time.monotonic() + missed_after)
        return None if opened is None else (opened - restored).total_seconds()
    confirmed = api.fault(fault, "start", sensor)
    opened = wait_for_alert(api, kind, sensor, confirmed, time.monotonic() + missed_after)
    api.fault(fault, "stop", sensor)
    return None if opened is None else (opened - confirmed).total_seconds()


# ---------- the numbers ----------

def up(value, places=2):
    """Round UP, so a figure is never better than it was."""
    scale = 10 ** places
    return math.ceil(value * scale - 1e-9) / scale


def describe(delays, trials):
    got = [d for d in delays if d is not None]
    return {
        "trials": trials,
        "missed": trials - len(got),
        "delays_s": delays,
        "median_s": up(statistics.median(got)) if got else None,
        "max_s": up(max(got)) if got else None,
        "min_s": up(min(got)) if got else None,
    }


async def database_numbers(since, until):
    import asyncpg
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    try:
        rows, size = await conn.fetchrow(
            "SELECT count(*), pg_total_relation_size('readings') FROM readings")
        quiet = await conn.fetchrow(
            "SELECT count(*) AS n, "
            "percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM received_at - recorded_at)) AS p50, "
            "percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM received_at - recorded_at)) AS p95, "
            "max(extract(epoch FROM received_at - recorded_at)) AS worst "
            "FROM readings WHERE received_at >= $1 AND received_at < $2", since, until)
        return {
            "readings_rows": rows,
            "readings_total_bytes": size,
            "bytes_per_row": size / rows if rows else None,   # includes the primary key and received_at index
            "quiet_window_rows": quiet["n"],
            "quiet_window_rows_per_second": quiet["n"] / (until - since).total_seconds(),
            "lag_p50_s": float(quiet["p50"]), "lag_p95_s": float(quiet["p95"]), "lag_max_s": float(quiet["worst"]),
        }
    finally:
        await conn.close()


def machine():
    """What the containers can see. This is the Docker VM, not necessarily the whole computer."""
    info = {"python": sys.version.split()[0], "cpus_visible": os.cpu_count()}
    try:
        with open("/proc/meminfo") as f:
            info["memory_kb_visible"] = int(f.readline().split()[1])
        with open("/proc/version") as f:
            info["kernel"] = f.read().strip()
    except OSError:
        pass
    return info


# ---------- the table ----------

def cell(r):
    return f"median {r['median_s']:.2f} / max {r['max_s']:.2f}" if r["median_s"] is not None else "no alert at all"


def merged(parts):
    delays = [d for p in parts for d in p["delays_s"]]
    return describe(delays, sum(p["trials"] for p in parts))


def table(results):
    t = results["trials"]
    silent = merged([t["silent gps"], t["silent imu"], t["silent battery"]])
    frozen_fast = merged([t["frozen gps"], t["frozen imu"]])
    fa = results["false_alerts"]["by_kind"]
    rows = [
        ("Sensor silent",
         f"{cell(silent)} (n={silent['trials']}; gps {t['silent gps']['median_s']}, imu {t['silent imu']['median_s']}, "
         f"battery {t['silent battery']['median_s']} median)",
         f"{silent['missed']} of {silent['trials']}", f"{fa.get('silent', 0)}"),
        ("Value frozen",
         f"gps+imu {cell(frozen_fast)} (n={frozen_fast['trials']}); battery {cell(t['frozen battery'])} (n={t['frozen battery']['trials']})",
         f"gps+imu {frozen_fast['missed']} of {frozen_fast['trials']}; battery {t['frozen battery']['missed']} of {t['frozen battery']['trials']}",
         f"{fa.get('frozen', 0)}"),
        ("Burst of old readings", f"{cell(t['burst'])} (n={t['burst']['trials']}, {DROP_SECONDS} s drop)",
         f"{t['burst']['missed']} of {t['burst']['trials']}", f"{fa.get('stale_burst', 0)}"),
    ]
    head = ("FAULT", "SECONDS UNTIL ALERT", "MISSED", "FALSE ALERTS IN 10 MIN")
    lines = ["| " + " | ".join(head) + " |", "|---|---|---|---|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, help="use this many trials for every fault (for a short proof run)")
    ap.add_argument("--quiet-seconds", type=int, default=600, help="length of the no-fault run (default 600 = 10 minutes)")
    ap.add_argument("--seed", type=int, default=int(time.time()), help="for the random waits; printed so a run can be repeated")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()
    rng = random.Random(args.seed)

    results = {"started_at": datetime.now(timezone.utc).isoformat(), "seed": args.seed, "machine_seen_by_container": machine(),
               "short_run": args.trials is not None or args.quiet_seconds != 600, "trials": {}}

    def save():
        with open(args.out, "w") as f:
            json.dump(results, f, indent=2)

    api = Api()
    api.login()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(130))
    try:
        say("checking the system and clearing any faults")
        stop_everything(api)
        if not settle(api, "at the start"):
            sys.exit("the system is not LIVE and quiet. Look at the page first.")

        # 1. false alerts: nothing is touched for the whole window
        say(f"false-alert run: {args.quiet_seconds} s with no faults")
        window_start = datetime.now(timezone.utc)
        end = time.monotonic() + args.quiet_seconds
        while time.monotonic() < end:
            time.sleep(min(30, max(0.0, end - time.monotonic())))
            say(f"  {int(end - time.monotonic())} s left, alerts so far: {len(opened_since(api, window_start))}")
        window_end = datetime.now(timezone.utc)
        false_alerts = opened_since(api, window_start)
        by_kind = {}
        for a in false_alerts:
            by_kind[a["kind"]] = by_kind.get(a["kind"], 0) + 1
        results["false_alerts"] = {"window_seconds": args.quiet_seconds, "total": len(false_alerts), "by_kind": by_kind,
                                   "alerts": [{"kind": a["kind"], "sensor": a["sensor"], "opened_at": a["opened_at"]} for a in false_alerts]}
        results["database"] = asyncio.run(database_numbers(window_start, window_end))
        save()
        say(f"  false alerts: {len(false_alerts)}")

        # 2. the faults
        for name, fault, sensor, kind, full_trials, missed_after in PLAN:
            n = args.trials or full_trials
            say(f"{name}: {n} trials")
            delays = []
            for i in range(1, n + 1):
                d = trial(api, rng, fault, sensor, kind, missed_after)
                delays.append(d)
                say(f"  {name} {i}/{n}: " + ("MISSED" if d is None else f"{d:.2f} s"))
                stop_everything(api)
                settle(api, f"after {name} {i}")
            results["trials"][name] = describe(delays, n)
            save()
    finally:
        try:
            stop_everything(api)
        except Exception:
            pass
        results["finished_at"] = datetime.now(timezone.utc).isoformat()
        save()

    results["readme_table"] = table(results)
    save()
    print()
    print(results["readme_table"])
    print()
    d = results["database"]
    print(f"bytes per row: {d['bytes_per_row']:.1f} ({d['readings_rows']} rows, {d['readings_total_bytes']} bytes incl. indexes)")
    print(f"rows per second (quiet window): {d['quiet_window_rows_per_second']:.2f}")
    print(f"received_at - recorded_at: p50 {d['lag_p50_s']:.3f} s, p95 {d['lag_p95_s']:.3f} s, max {d['lag_max_s']:.3f} s")
    print(f"results written to {args.out}")
    if results["short_run"]:
        print("THIS WAS A SHORT RUN. Do not put these numbers in the README.")


def opened_since(api, since):
    return [a for a in api.alerts("all") if parse(a["opened_at"]) >= since]


if __name__ == "__main__":
    main()
