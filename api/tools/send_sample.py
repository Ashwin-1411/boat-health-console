#!/usr/bin/env python3
"""Send sample batches to /ingest, with the times moved to be relative to now.

Each file in samples/ has an "anchor" time. It stands for "now": every
recorded_at is moved by (now - anchor). So "20 seconds old" stays 20
seconds old and "60 seconds in the future" stays in the future, however
long ago the file was written.

Each file also says what the API should answer ("expect"). The tool
checks it and exits with 1 if any sample gives a different result.

Examples:
    python api/tools/send_sample.py good
    python api/tools/send_sample.py samples/late_burst.json -v
    python api/tools/send_sample.py --all
    docker compose exec api python tools/send_sample.py --all

Only the Python standard library is used.
Note: sample readings are real rows, so they mix with the simulator's data.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def find_samples_dir() -> Path:
    here = Path(__file__).resolve().parent
    # in the api container: /srv/tools next to /srv/samples; in the repo: api/tools, samples at the root
    for candidate in (here.parent / "samples", here.parent.parent / "samples"):
        if candidate.is_dir():
            return candidate
    sys.exit("Cannot find the samples folder. Pass a file path instead.")


def resolve(name: str) -> Path:
    path = Path(name)
    if path.is_file():
        return path
    folder = find_samples_dir()
    for candidate in (folder / name, folder / f"{name}.json"):
        if candidate.is_file():
            return candidate
    sys.exit(f"No sample called {name!r}")


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def rewrite_times(sample: dict, now: datetime) -> dict:
    """Return the body to send: readings with recorded_at moved relative to now."""
    shift = now - parse_time(sample["anchor"])
    readings = []
    for reading in sample["readings"]:
        moved = dict(reading)
        moved["recorded_at"] = (parse_time(reading["recorded_at"]) + shift).isoformat()
        readings.append(moved)
    return {"readings": readings}


def post(url: str, key: str, body: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        f"{url}/ingest",
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "X-Device-Key": key},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def differences(expect: dict, status: int, reply: dict) -> list[str]:
    """What in the reply does not match the sample's "expect"?"""
    problems = []
    if status != expect["status"]:
        problems.append(f"status {status}, expected {expect['status']}")
    if status == 200:
        for key in ("received", "stored"):
            if key in expect and reply.get(key) != expect[key]:
                problems.append(f"{key} {reply.get(key)}, expected {expect[key]}")
    else:
        error = reply.get("error", {})
        if "code" in expect and error.get("code") != expect["code"]:
            problems.append(f"code {error.get('code')}, expected {expect['code']}")
        first = (error.get("details") or [{}])[0]
        for key in ("index", "field"):
            if key in expect and first.get(key) != expect[key]:
                problems.append(f"{key} {first.get(key)}, expected {expect[key]}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("samples", nargs="*", help="sample names (good) or file paths")
    parser.add_argument("--all", action="store_true", help="send every sample in the samples folder")
    parser.add_argument("--url", default=os.environ.get("API_URL", "http://localhost:8000"))
    parser.add_argument("--key", default=os.environ.get("DEVICE_KEY", "dev-device-key"))
    parser.add_argument("--dry-run", action="store_true", help="print the rewritten body, send nothing")
    parser.add_argument("-v", "--verbose", action="store_true", help="print the full reply")
    args = parser.parse_args()

    if args.all:
        files = sorted(find_samples_dir().glob("*.json"))
    else:
        files = [resolve(name) for name in args.samples]
    if not files:
        parser.error("give a sample name, or --all")

    failures = 0
    for path in files:
        sample = json.loads(path.read_text(encoding="utf-8"))
        body = rewrite_times(sample, datetime.now(timezone.utc))
        if args.dry_run:
            print(json.dumps(body, indent=2))
            continue
        try:
            status, reply = post(args.url, args.key, body)
        except OSError as err:
            sys.exit(f"Cannot reach {args.url}: {err}")

        problems = differences(sample["expect"], status, reply)
        failures += bool(problems)
        verdict = "PASS" if not problems else "FAIL (" + "; ".join(problems) + ")"
        print(f"{path.name:18} HTTP {status}  {verdict}")
        if args.verbose or problems:
            print("   ", json.dumps(reply))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
