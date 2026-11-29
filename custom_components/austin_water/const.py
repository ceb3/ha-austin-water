"""Constants for the WaterSmart integration."""

from datetime import timedelta
from enum import StrEnum, auto
from typing import Final

ATTRIBUTION: Final = "Data scraped from WaterSmart"
DOMAIN: Final = "austin_water"
MANUFACTURER: Final = "WaterSmart by VertexOne"
PORTAL_HOST: Final = "austintx.watersmart.com"
AUTH_SESSION_COOKIE: Final = "auth_session"
CONF_AUTH_SESSION: Final = "auth_session"
DEFAULT_SCAN_INTERVAL = timedelta(hours=1)


class SensorKey(StrEnum):
    """Converter key enumeration class."""

    GALLONS_FOR_MOST_RECENT_HOUR = auto()
    GALLONS_FOR_MOST_RECENT_FULL_DAY_KEY = auto()
