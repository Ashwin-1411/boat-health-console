"""Boat simulator. Phase 1: starts, reads its settings and logs once a second.

The signal model, faults and sender come in later phases.
"""

import os
import time

SIM_SEED = int(os.environ.get("SIM_SEED", "42"))
API_URL = os.environ.get("API_URL", "http://api:8000")


def main() -> None:
    print(f"simulator started: seed={SIM_SEED} api={API_URL}", flush=True)
    tick = 0
    while True:
        tick += 1
        print(f"simulator tick {tick}", flush=True)
        time.sleep(1)


if __name__ == "__main__":
    main()
