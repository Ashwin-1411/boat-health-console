"""Settings, read once from environment variables."""

import os

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://boat:boat_dev_password@db:5432/boat"
)
DEVICE_KEY = os.environ.get("DEVICE_KEY", "dev-device-key")
SIMULATOR_URL = os.environ.get("SIMULATOR_URL", "http://simulator:9000")
RETENTION_HOURS = int(os.environ.get("RETENTION_HOURS", "24"))
