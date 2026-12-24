"""The three faults, and the check of a fault request.

- silent (one sensor): the sensor produces no readings.
- frozen (one sensor): the last good value repeats, with fresh timestamps.
- link_drop (whole boat): sending stops, readings keep queueing.

Starting a fault that is already on, or stopping one that is off,
is allowed and changes nothing.
"""

SENSORS = ("gps", "battery", "imu")
FAULTS = ("silent", "frozen", "link_drop")
ACTIONS = ("start", "stop")
PER_SENSOR = ("silent", "frozen")


class RequestError(ValueError):
    """The fault request is not valid. Carries the field and a plain message."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


def parse_request(body) -> tuple[str, str, str | None]:
    """Check {"fault", "action", "sensor"} and return (fault, action, sensor)."""
    if not isinstance(body, dict):
        raise RequestError("body", "must be an object")
    extra = set(body) - {"fault", "action", "sensor"}
    if extra:
        raise RequestError(sorted(extra)[0], "is not allowed")

    fault = body.get("fault")
    if fault not in FAULTS:
        raise RequestError("fault", f"must be one of {', '.join(FAULTS)}")
    action = body.get("action")
    if action not in ACTIONS:
        raise RequestError("action", f"must be one of {', '.join(ACTIONS)}")

    sensor = body.get("sensor")
    if fault in PER_SENSOR:
        if sensor is None:
            raise RequestError("sensor", f"is required for {fault}")
        if sensor not in SENSORS:
            raise RequestError("sensor", f"must be one of {', '.join(SENSORS)}")
    elif "sensor" in body:
        raise RequestError("sensor", "is not allowed for link_drop, which affects the whole boat")
    return fault, action, sensor


class Faults:
    def __init__(self):
        self.silent = {s: False for s in SENSORS}
        self.frozen = {s: False for s in SENSORS}
        self.link_drop = False

    def apply(self, fault: str, action: str, sensor: str | None) -> bool:
        """Start or stop a fault. Returns True if something changed."""
        on = action == "start"
        if fault == "link_drop":
            changed = self.link_drop != on
            self.link_drop = on
        else:
            state = self.silent if fault == "silent" else self.frozen
            changed = state[sensor] != on
            state[sensor] = on
        return changed

    def snapshot(self) -> dict:
        return {
            "silent": dict(self.silent),
            "frozen": dict(self.frozen),
            "link_drop": self.link_drop,
        }
