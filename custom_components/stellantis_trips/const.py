"""Constants for the Stellantis Trips integration."""

from __future__ import annotations

DOMAIN = "stellantis_trips"

CONF_BRAND = "brand"
CONF_COUNTRY = "country"
CONF_TOKENS = "tokens"
CONF_VEHICLES = "vehicles"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_STORE_LOCATIONS = "store_locations"

DEFAULT_SCAN_INTERVAL = 30  # minutes
MIN_SCAN_INTERVAL = 15
MAX_SCAN_INTERVAL = 360
DEFAULT_STORE_LOCATIONS = False
CONF_SHOW_PANEL = "show_panel"
DEFAULT_SHOW_PANEL = True
CONF_LIVE_POSITION = "live_position"
DEFAULT_LIVE_POSITION = False
CONF_SHOW_MAP = "show_map"
DEFAULT_SHOW_MAP = False

API_BASE = "https://api.groupe-psa.com"
VEHICLES_URL = f"{API_BASE}/connectedcar/v4/user/vehicles"
TRIPS_URL = VEHICLES_URL + "/{vehicle_id}/trips"

# The API only keeps trips from the moment the vehicle was linked to the
# account, so a very early start date simply means "everything".
HISTORY_START = "2015-01-01T00:00:00"

# Re-read this long before the newest stored trip, so trips that were still
# running (or incomplete) during the previous poll get refreshed.
OVERLAP_DAYS = 2

MAX_PAGES = 200
STORAGE_VERSION = 1
SERVICE_REFRESH = "refresh"
