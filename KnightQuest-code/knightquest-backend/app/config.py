"""App settings. Override any of these with environment variables (KQ_*)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DATABASE_URL = os.getenv("KQ_DATABASE_URL", f"sqlite:///{BASE_DIR / 'knightquest.db'}")

# Signs login tokens. CHANGE THIS outside of a class demo.
SECRET_KEY = os.getenv("KQ_SECRET_KEY", "dev-only-change-me")
TOKEN_TTL_SECONDS = int(os.getenv("KQ_TOKEN_TTL_SECONDS", 8 * 3600))

# When set, logging in as an admin also needs this password. tools/demo_server.py --online
# always sets one, because anyone with the public link can reach the login page.
ADMIN_PASSWORD = os.getenv("KQ_ADMIN_PASSWORD", "")

# Tags broadcast an ID that changes every window, so a copied ID goes stale.
TAG_WINDOW_SECONDS = int(os.getenv("KQ_TAG_WINDOW_SECONDS", 300))

# A tag that hasn't reported in this long is shown as offline on the admin dashboard.
TAG_OFFLINE_AFTER_SECONDS = int(os.getenv("KQ_TAG_OFFLINE_AFTER_SECONDS", 600))
TAG_LOW_BATTERY_PERCENT = 20

# Wi-Fi access points authenticate to /telemetry with one of these keys.
ACCESS_POINT_KEYS = set(filter(None, os.getenv("KQ_AP_KEYS", "ap-demo-key").split(",")))

# Dev mode turns on helper endpoints that simulate a phone hearing tags.
DEV_MODE = os.getenv("KQ_DEV_MODE", "1") == "1"

# Average walking speed in meters/second, used for time estimates.
WALKING_SPEED = 1.3
