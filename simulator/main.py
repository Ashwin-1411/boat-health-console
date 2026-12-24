"""Boat simulator: makes readings from the seeded model and sends them to the API."""

import asyncio
import os
import signal
import time
from datetime import datetime, timedelta, timezone

import httpx

import model
from sender import Sender, http_post

SIM_SEED = int(os.environ.get("SIM_SEED", "42"))
API_URL = os.environ.get("API_URL", "http://api:8000")
DEVICE_KEY = os.environ.get("DEVICE_KEY", "dev-device-key")

BASE_HZ = 20                    # the fastest sensor (imu) sets the loop rate
QUEUE_SECONDS = 2 * 60 * 60     # the queue holds 2 hours of readings
QUEUE_CAP = sum(model.RATES_HZ.values()) * QUEUE_SECONDS


class Producer:
    """Makes a reading for every sensor tick that is due, and queues it."""

    def __init__(self, seed: int, sender: Sender):
        self.seed = seed
        self.sender = sender
        self.battery_cycle = 0

    def make_reading(self, sensor: str, tick: int, when: datetime) -> dict:
        return {
            "sensor": sensor,
            "recorded_at": when.isoformat(),
            "seq": tick,
            "values": model.values(self.seed, sensor, tick),
        }

    def produce(self, base_tick: int, when: datetime) -> None:
        # imu ticks on every base tick, gps and battery once per second
        self.sender.add(self.make_reading("imu", base_tick, when))
        if base_tick % BASE_HZ == 0:
            second = base_tick // BASE_HZ
            self.sender.add(self.make_reading("gps", second, when))
            self.sender.add(self.make_reading("battery", second, when))
            cycle = model.battery_cycle(self.seed, second)
            if cycle != self.battery_cycle:
                self.battery_cycle = cycle
                print(f"simulated battery swap (battery number {cycle + 1})", flush=True)

    async def run(self) -> None:
        start_wall = datetime.now(timezone.utc)
        start_mono = time.monotonic()
        base_tick = 0
        while True:
            delay = start_mono + base_tick / BASE_HZ - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            # recorded_at is the sensor's clock: start time plus the tick's offset
            when = start_wall + timedelta(seconds=base_tick / BASE_HZ)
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
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    async with httpx.AsyncClient(timeout=5.0) as client:
        sender = Sender(http_post(client, API_URL, DEVICE_KEY), cap=QUEUE_CAP)
        producer = Producer(SIM_SEED, sender)
        tasks = [
            asyncio.create_task(producer.run()),
            asyncio.create_task(sender.run()),
            asyncio.create_task(log_stats(sender)),
        ]
        await stop.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    print("simulator stopped", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
