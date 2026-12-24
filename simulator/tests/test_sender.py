import asyncio

from sender import Sender


class FakeApi:
    """Stands in for the API. Records every batch it accepts."""

    def __init__(self):
        self.statuses = []   # statuses to return, one per call; empty means 200
        self.received = []   # readings accepted, in order
        self.calls = 0

    async def post(self, batch):
        self.calls += 1
        status = self.statuses.pop(0) if self.statuses else 200
        if status == "down":
            raise ConnectionError("api is down")
        if 200 <= status < 300:
            self.received.extend(batch)
        return status


def run(coro):
    return asyncio.run(coro)


def readings(n, start=0):
    return [{"seq": i} for i in range(start, start + n)]


def make(api, cap=1000):
    return Sender(api.post, cap=cap)


def test_sends_up_to_20_oldest_readings_per_batch():
    api = FakeApi()
    sender = make(api)
    for r in readings(45):
        sender.add(r)
    run(sender.send_once())
    assert [r["seq"] for r in api.received] == list(range(20))
    assert len(sender.queue) == 25


def test_everything_arrives_in_order():
    api = FakeApi()
    sender = make(api)
    for r in readings(95):
        sender.add(r)
    while sender.queue:
        run(sender.send_once())
    assert [r["seq"] for r in api.received] == list(range(95))
    assert api.calls == 5


def test_failed_post_keeps_the_batch_and_retries_in_order():
    api = FakeApi()
    api.statuses = ["down", 503, 500]
    sender = make(api)
    for r in readings(30):
        sender.add(r)
    assert run(sender.send_once()) == "retry"
    # readings made while the API is down queue up behind the old ones
    for r in readings(5, start=30):
        sender.add(r)
    assert run(sender.send_once()) == "retry"
    assert run(sender.send_once()) == "retry"
    assert api.received == []
    while sender.queue:
        run(sender.send_once())
    assert [r["seq"] for r in api.received] == list(range(35))


def test_queue_cap_drops_oldest_and_counts_them():
    api = FakeApi()
    sender = make(api, cap=10)
    for r in readings(25):
        sender.add(r)
    assert sender.dropped == 15
    assert [r["seq"] for r in sender.queue] == list(range(15, 25))


def test_cap_also_holds_when_a_batch_is_put_back():
    api = FakeApi()
    api.statuses = ["down"]
    sender = make(api, cap=25)
    for r in readings(25):
        sender.add(r)

    async def scenario():
        async def slow_down(batch):
            sender.add({"seq": 100})  # a new reading arrives while the post is in flight
            sender.add({"seq": 101})
            raise ConnectionError("down")
        sender.post = slow_down
        await sender.send_once()

    run(scenario())
    assert len(sender.queue) == 25
    assert sender.dropped == 2
    assert [r["seq"] for r in sender.queue][-2:] == [100, 101]


def test_a_bad_request_is_dropped_not_retried_forever():
    api = FakeApi()
    api.statuses = [422]
    sender = make(api)
    for r in readings(30):
        sender.add(r)
    assert run(sender.send_once()) == "rejected"
    assert sender.rejected == 20
    assert len(sender.queue) == 10


def test_paused_sender_sends_nothing_and_keeps_queueing():
    api = FakeApi()
    sender = make(api)
    sender.paused = True
    for r in readings(50):
        sender.add(r)
    assert run(sender.send_once()) == "idle"
    assert api.calls == 0 and len(sender.queue) == 50
    sender.paused = False
    while sender.queue:
        run(sender.send_once())
    assert [r["seq"] for r in api.received] == list(range(50))
