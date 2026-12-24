"""Unit tests for validate_batch. It is pure, so no database is needed."""

from datetime import datetime, timezone

from app.ingest import MAX_BATCH, validate_batch

NOW = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)

GPS = {"lat": 13.05, "lon": 80.28, "speed_mps": 1.5, "heading_deg": 90.0}
BATTERY = {"soc_pct": 87.3, "voltage": 12.1}
IMU = {"ax": 0.01, "ay": -0.02, "az": 1.0, "gx": 0.5, "gy": 0.1, "gz": -0.3}


def reading(sensor="gps", values=None, at="2026-12-25T09:59:59Z", seq=1, **extra):
    base = {"sensor": sensor, "recorded_at": at, "seq": seq,
            "values": values if values is not None else {"gps": GPS, "battery": BATTERY, "imu": IMU}[sensor]}
    base.update(extra)
    return base


def batch(*readings):
    return {"readings": list(readings)}


def problems_for(body):
    readings, problems = validate_batch(body, NOW)
    assert readings == []
    return problems


def test_good_batch_is_accepted():
    readings, problems = validate_batch(batch(reading("gps"), reading("battery"), reading("imu")), NOW)
    assert problems == [] and len(readings) == 3


def test_old_readings_are_accepted():
    readings, problems = validate_batch(batch(reading(at="2026-12-25T09:00:00Z")), NOW)
    assert problems == [] and len(readings) == 1


def test_time_with_offset_is_accepted_and_made_utc():
    readings, _ = validate_batch(batch(reading(at="2026-12-25T15:29:59+05:30")), NOW)
    assert readings[0][1] == datetime(2026, 12, 25, 9, 59, 59, tzinfo=timezone.utc)


def test_unknown_sensor_names_index_and_field():
    p = problems_for(batch(reading("gps"), reading("gps", at="2026-12-25T09:59:58Z") | {"sensor": "radar"}))
    assert (p[0]["index"], p[0]["field"]) == (1, "sensor")


def test_missing_and_extra_fields():
    r = reading("gps")
    del r["seq"]
    r["colour"] = "red"
    fields = {(p["index"], p["field"]) for p in problems_for(batch(r))}
    assert fields == {(0, "seq"), (0, "colour")}


def test_missing_and_extra_value_fields():
    values = dict(GPS)
    del values["lat"]
    values["depth"] = 3
    fields = {p["field"] for p in problems_for(batch(reading("gps", values)))}
    assert fields == {"values.lat", "values.depth"}


def test_nan_and_infinity_are_rejected():
    for bad in (float("nan"), float("inf"), float("-inf")):
        p = problems_for(batch(reading("gps", GPS | {"speed_mps": bad})))
        assert p[0]["field"] == "values.speed_mps"


def test_out_of_range_values_are_rejected():
    assert problems_for(batch(reading("gps", GPS | {"lat": 95})))[0]["field"] == "values.lat"
    assert problems_for(batch(reading("gps", GPS | {"lon": -181})))[0]["field"] == "values.lon"
    assert problems_for(batch(reading("battery", BATTERY | {"soc_pct": 100.1})))[0]["field"] == "values.soc_pct"
    assert problems_for(batch(reading("battery", BATTERY | {"soc_pct": -0.1})))[0]["field"] == "values.soc_pct"


def test_booleans_and_strings_are_not_numbers():
    assert problems_for(batch(reading("gps", GPS | {"lat": True})))[0]["field"] == "values.lat"
    assert problems_for(batch(reading("gps", GPS | {"lat": "13.05"})))[0]["field"] == "values.lat"


def test_time_without_zone_is_rejected():
    p = problems_for(batch(reading(at="2026-12-25T09:59:59")))
    assert p[0]["field"] == "recorded_at" and "time zone" in p[0]["message"]


def test_not_a_time_is_rejected():
    assert problems_for(batch(reading(at="yesterday")))[0]["field"] == "recorded_at"
    assert problems_for(batch(reading(at=12345)))[0]["field"] == "recorded_at"


def test_future_time_limit_is_5_seconds():
    ok, problems = validate_batch(batch(reading(at="2026-12-25T10:00:05Z")), NOW)
    assert problems == [] and len(ok) == 1
    p = problems_for(batch(reading(at="2026-12-25T10:00:05.001Z")))
    assert p[0]["field"] == "recorded_at" and "future" in p[0]["message"]


def test_one_bad_reading_rejects_the_whole_batch():
    p = problems_for(batch(reading("gps"), reading("imu"), reading("gps", GPS | {"lat": 99})))
    assert len(p) == 1 and p[0]["index"] == 2


def test_batch_size_limits():
    assert problems_for({"readings": []})[0]["field"] == "readings"
    too_many = {"readings": [reading(at=f"2026-12-25T09:00:00.{i:06d}Z") for i in range(MAX_BATCH + 1)]}
    assert problems_for(too_many)[0]["field"] == "readings"
    just_enough = {"readings": [reading(at=f"2026-12-25T09:00:00.{i:06d}Z") for i in range(MAX_BATCH)]}
    assert validate_batch(just_enough, NOW)[1] == []


def test_wrong_body_shape():
    assert problems_for([reading()])[0]["field"] == "body"
    assert problems_for({"readings": [reading()], "extra": 1})[0]["field"] == "body"
    assert problems_for({"readings": "no"})[0]["field"] == "readings"
    assert problems_for({"readings": [5]})[0]["index"] == 0
