"""The FIFO sender.

One queue, oldest first. Every 100 ms it sends up to 20 of the oldest
readings to the API as one batch. If the send fails, the batch goes back
to the front of the queue and is tried again, so order is kept and nothing
is lost. The queue is capped; when it is full the oldest reading is
dropped and counted.
"""

import asyncio
import time
from collections import deque

SEND_EVERY_S = 0.1
BATCH_SIZE = 20  # 20 readings every 100 ms = at most 200 readings per second


class Sender:
    def __init__(self, post, cap: int, batch_size: int = BATCH_SIZE):
        # post(batch) -> HTTP status code. It raises if the API cannot be reached.
        self.post = post
        self.cap = cap
        self.batch_size = batch_size
        self.queue = deque()
        self.paused = False  # True while a link_drop fault is on
        self.sent = 0
        self.dropped = 0   # lost because the queue was full
        self.rejected = 0  # refused by the API as invalid (4xx); retrying cannot help
        self.failing = False

    def add(self, reading: dict) -> None:
        if len(self.queue) >= self.cap:
            self.queue.popleft()
            self.dropped += 1
        self.queue.append(reading)

    async def send_once(self) -> str:
        """Try to send one batch. Returns "idle", "sent", "rejected" or "retry"."""
        if self.paused or not self.queue:
            return "idle"

        count = min(self.batch_size, len(self.queue))
        batch = [self.queue.popleft() for _ in range(count)]
        try:
            status = await self.post(batch)
            problem = f"HTTP {status}"
        except Exception as exc:  # API down, connection refused, timeout, ...
            status = None
            problem = type(exc).__name__

        if status is not None and 200 <= status < 300:
            self.sent += count
            if self.failing:
                self.failing = False
                print(f"ingest recovered, {len(self.queue)} readings waiting", flush=True)
            return "sent"

        retryable = status is None or status >= 500 or status in (408, 429)
        if not retryable:
            self.rejected += count
            print(f"ingest refused a batch of {count} ({problem}); dropped it", flush=True)
            return "rejected"

        # Keep the batch: put it back in front, in its original order.
        self.queue.extendleft(reversed(batch))
        while len(self.queue) > self.cap:
            self.queue.popleft()
            self.dropped += 1
        if not self.failing:
            self.failing = True
            print(f"ingest failing ({problem}); keeping {len(self.queue)} readings and retrying", flush=True)
        return "retry"

    async def run(self) -> None:
        next_at = time.monotonic()
        while True:
            await self.send_once()
            next_at += SEND_EVERY_S
            delay = next_at - time.monotonic()
            if delay < 0:  # a slow send: do not try to catch up with extra sends
                next_at = time.monotonic()
                delay = 0
            await asyncio.sleep(delay)


def http_post(client, api_url: str, device_key: str):
    """Build the post(batch) function used by the Sender."""

    async def post(batch: list) -> int:
        response = await client.post(
            f"{api_url}/ingest",
            json={"readings": batch},
            headers={"X-Device-Key": device_key},
        )
        if 400 <= response.status_code < 500:
            print(f"ingest said {response.status_code}: {response.text[:300]}", flush=True)
        return response.status_code

    return post
