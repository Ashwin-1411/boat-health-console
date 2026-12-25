"""Boat simulator: makes readings from the seeded model and sends them to the API."""

import asyncio
import os
from datetime import datetime, timedelta, timezone

import httpx
import uvicorn

import model
from control import make_app
from faults import Faults
from sender import Sender, http_post

SIM_SEED = int(os.environ.get("SIM_SEED", "42"))
API_URL = os.environ.get("API_URL", "http://api:8000")
DEVICE_KEY = os.environ.get("DEVICE_KEY", "dev-device-key")
CONTROL_PORT = int(os.environ.get("CONTROL_PORT", "9000"))

BASE_HZ = 20                    # the fastest sensor (imu) sets the loop rate
QUEUE_SECONDS = 2 * 60 * 60     # the queue holds 2 hours of readings
QUEUE_CAP = sum(model.RATES_HZ.values()) * QUEUE_SECONDS


MAX_LAG_S = 5.0


def clock_jumped(scheduled: datetime, now_wall: datetime) -> bool:
    """True if the sensor time and the wall clock are far apart, either way.
    Behind: the laptop slept. Ahead: the wall clock was stepped back (the API refuses readings
    from more than 5 s in the future). A normal late tick is a few milliseconds, and a link drop
    delays sending, not producing."""
    return abs((now_wall - scheduled).total_seconds()) > MAX_LAG_S


def seconds_until(scheduled: datetime, now_wall: datetime) -> float:
    """How long to wait before this tick is due. Measured on the wall clock, the same clock that
    recorded_at is stamped from, so the two cannot drift apart (a monotonic clock slowly does,
    in the Docker VM: about 0.36 s an hour)."""
    return (scheduled - now_wall).total_seconds()


class Producer:
    """Makes a reading for every sensor tick that is due, and queues it."""

    def __init__(self, seed: int, sender: Sender, faults: Faults):
        self.seed = seed
        self.sender = sender
        self.faults = faults
        self.battery_cycle = 0
        self.last_good = {}  # sensor -> the last values made while not frozen

    def make_reading(self, sensor: str, tick: int, when: datetime) -> dict | None:
        if self.faults.silent[sensor]:
            return None  # a silent sensor produces nothing
        values = model.values(self.seed, sensor, tick)
        if self.faults.frozen[sensor] and sensor in self.last_good:
            # frozen: the last good value again, but with a fresh timestamp
            values = dict(self.last_good[sensor])
        else:
            self.last_good[sensor] = values
        return {"sensor": sensor, "recorded_at": when.isoformat(), "seq": tick, "values": values}

    def produce(self, base_tick: int, when: datetime) -> None:
        due = [("imu", base_tick)]  # imu ticks on every base tick
        if base_tick % BASE_HZ == 0:  # gps and battery once per second
            second = base_tick // BASE_HZ
            due += [("gps", second), ("battery", second)]
            cycle = model.battery_cycle(self.seed, second)
            if cycle != self.battery_cycle:
                self.battery_cycle = cycle
                print(f"simulated battery swap (battery number {cycle + 1})", flush=True)
        for sensor, tick in due:
            reading = self.make_reading(sensor, tick, when)
            if reading is not None:
                self.sender.add(reading)

    async def run(self) -> None:
        start_wall = datetime.now(timezone.utc)
        base_tick = 0
        while True:
            # recorded_at is the sensor's clock: start time plus the tick's offset
            when = start_wall + timedelta(seconds=base_tick / BASE_HZ)
            now_wall = datetime.now(timezone.utc)
            if clock_jumped(when, now_wall):
                # The machine slept (behind) or the clock was stepped back (ahead).
                # Start the schedule again from now, or every reading would be old, or
                # in the future, for ever.
                start_wall = now_wall - timedelta(seconds=base_tick / BASE_HZ)
                when = now_wall
            else:
                delay = seconds_until(when, now_wall)
                if delay > 0:
                    await asyncio.sleep(delay)
            self.produce(base_tick, when)
            base_tick += 1


async def log_stats(sender: Sender) -> None:
    while True:
        await asyncio.sleep(10)
        print(
            f"queue={len(sender.queue)} sent={sender.sent} "
            f"dropped={sender.dropped} rejected={sender.rejected}",
            flush=True,
        )


async def main() -> None:
    print(f"simulator started: seed={SIM_SEED} api={API_URL} queue_cap={QUEUE_CAP}", flush=True)
    faults = Faults()
    async with httpx.AsyncClient(timeout=5.0) as client:
        sender = Sender(http_post(client, API_URL, DEVICE_KEY), cap=QUEUE_CAP)
        producer = Producer(SIM_SEED, sender, faults)
        background = [
            asyncio.create_task(producer.run()),
            asyncio.create_task(sender.run()),
            asyncio.create_task(log_stats(sender)),
        ]
        server = uvicorn.Server(
            uvicorn.Config(make_app(faults, sender), host="0.0.0.0", port=CONTROL_PORT, log_level="warning")
        )
        try:
            # The control server runs in front. It also handles SIGTERM and SIGINT.
            await server.serve()
        finally:
            for task in background:
                task.cancel()
            await asyncio.gather(*background, return_exceptions=True)
    print("simulator stopped", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
