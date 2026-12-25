from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import model
from control import make_app
from faults import Faults, RequestError, parse_request
from main import Producer
from sender import Sender

T0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)


async def never_posts(batch):
    raise AssertionError("not expected to send")


def make():
    faults = Faults()
    sender = Sender(never_posts, cap=100_000)
    return faults, sender, Producer(42, sender, faults)


def run_seconds(producer, first, last):
    """Produce base ticks for whole seconds first..last-1 (20 base ticks each)."""
    for base in range(first * 20, last * 20):
        producer.produce(base, T0 + timedelta(seconds=base / 20))


def of(sender, sensor):
    return [r for r in sender.queue if r["sensor"] == sensor]


def test_normal_rates():
    _, sender, producer = make()
    run_seconds(producer, 0, 10)
    assert (len(of(sender, "gps")), len(of(sender, "battery")), len(of(sender, "imu"))) == (10, 10, 200)


def test_silent_sensor_produces_nothing_and_others_carry_on():
    faults, sender, producer = make()
    faults.apply("silent", "start", "gps")
    run_seconds(producer, 0, 5)
    assert of(sender, "gps") == []
    assert len(of(sender, "battery")) == 5 and len(of(sender, "imu")) == 100


def test_frozen_sensor_repeats_last_good_value_with_fresh_timestamps():
    faults, sender, producer = make()
    run_seconds(producer, 0, 3)
    last_good = of(sender, "gps")[-1]["values"]
    faults.apply("frozen", "start", "gps")
    run_seconds(producer, 3, 8)
    frozen = of(sender, "gps")[3:]
    assert len(frozen) == 5
    assert all(r["values"] == last_good for r in frozen)
    stamps = [r["recorded_at"] for r in frozen]
    assert stamps == sorted(set(stamps)) and stamps[0] > of(sender, "gps")[2]["recorded_at"]
    # other sensors are untouched and still change
    imu = [tuple(r["values"].values()) for r in of(sender, "imu")]
    assert len(set(imu)) == len(imu)


def test_value_moves_again_after_frozen_stops():
    faults, sender, producer = make()
    run_seconds(producer, 0, 3)
    faults.apply("frozen", "start", "gps")
    run_seconds(producer, 3, 6)
    faults.apply("frozen", "stop", "gps")
    run_seconds(producer, 6, 7)
    assert of(sender, "gps")[-1]["values"] == model.values(42, "gps", 6)


def test_link_drop_stops_sending_but_readings_keep_queueing():
    faults, sender, producer = make()
    client = TestClient(make_app(faults, sender))
    client.post("/faults", json={"fault": "link_drop", "action": "start"})
    assert sender.paused
    run_seconds(producer, 0, 15)
    assert len(sender.queue) == 15 * 22
    client.post("/faults", json={"fault": "link_drop", "action": "stop"})
    assert not sender.paused


def test_start_and_stop_are_idempotent():
    faults = Faults()
    assert faults.apply("silent", "start", "imu") is True
    assert faults.apply("silent", "start", "imu") is False
    assert faults.apply("silent", "stop", "imu") is True
    assert faults.apply("silent", "stop", "imu") is False
    assert faults.snapshot()["silent"]["imu"] is False


@pytest.mark.parametrize("body, field", [
    ({"fault": "silent", "action": "start"}, "sensor"),                          # sensor required
    ({"fault": "frozen", "action": "start"}, "sensor"),
    ({"fault": "link_drop", "action": "start", "sensor": "gps"}, "sensor"),      # sensor rejected
    ({"fault": "silent", "action": "start", "sensor": "radar"}, "sensor"),
    ({"fault": "explode", "action": "start"}, "fault"),
    ({"fault": "silent", "action": "pause", "sensor": "gps"}, "action"),
    ({"fault": "silent", "action": "start", "sensor": "gps", "x": 1}, "x"),
    ([], "body"),
])
def test_bad_requests_are_refused(body, field):
    with pytest.raises(RequestError) as caught:
        parse_request(body)
    assert caught.value.field == field


def test_control_server_state_and_error_shape():
    faults, sender, _ = make()
    client = TestClient(make_app(faults, sender))
    assert client.get("/faults").json() == {
        "silent": {"gps": False, "battery": False, "imu": False},
        "frozen": {"gps": False, "battery": False, "imu": False},
        "link_drop": False,
    }
    for _ in range(2):  # twice: the second start changes nothing, still 200
        reply = client.post("/faults", json={"fault": "frozen", "action": "start", "sensor": "battery"})
        assert reply.status_code == 200 and reply.json()["frozen"]["battery"] is True

    bad = client.post("/faults", json={"fault": "silent", "action": "start"})
    assert bad.status_code == 422
    error = bad.json()["error"]
    assert error["code"] == "validation_error" and error["details"][0]["field"] == "sensor"
    assert client.post("/faults", content=b"nope").status_code == 400


def test_clock_jump_after_sleep_is_noticed():
    from datetime import datetime, timedelta, timezone
    from main import clock_jumped
    t = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    assert not clock_jumped(t, t + timedelta(milliseconds=30))       # normal jitter
    assert not clock_jumped(t, t + timedelta(seconds=4.9))
    assert clock_jumped(t, t + timedelta(seconds=5.1))               # the VM slept
    assert not clock_jumped(t, t - timedelta(seconds=3))             # a tick that is early is fine
    assert clock_jumped(t, t - timedelta(seconds=5.1))               # the wall clock was stepped back


def test_sensor_time_follows_the_wall_clock_and_cannot_drift_ahead_of_it():
    """Found by a 45 minute measurement run: pacing by the monotonic clock let recorded_at run
    0.36 s an hour ahead of the API's clock. After about 14 hours the API refuses readings from
    more than 5 s in the future. Pacing is now measured on the wall clock itself."""
    from datetime import datetime, timedelta, timezone
    from main import BASE_HZ, clock_jumped, seconds_until

    start = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    wall = start
    worst_ahead = 0.0
    for tick in range(int(BASE_HZ * 3600 * 20)):                      # 20 hours of ticks
        scheduled = start + timedelta(seconds=tick / BASE_HZ)
        wait = seconds_until(scheduled, wall)
        if wait > 0:
            wall += timedelta(seconds=wait * 1.0001)                  # a sleep that is 0.01 % too long
        assert not clock_jumped(scheduled, wall)
        worst_ahead = max(worst_ahead, (scheduled - wall).total_seconds())
    assert worst_ahead <= 0.0        # sensor time is never ahead of the wall clock when it is stamped
