"""Diagnostics with secrets and personal data removed."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import StellantisTripsConfigEntry

TO_REDACT = {
    "tokens",
    "access_token",
    "refresh_token",
    "id",
    "vin",
    "start_lat",
    "start_lon",
    "stop_lat",
    "stop_lon",
    "position",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: StellantisTripsConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "trips_per_vehicle": [len(trips) for trips in coordinator.trips.values()],
        "last_update_success": coordinator.last_update_success,
        "summaries": [
            async_redact_data({k: v for k, v in summary.items() if k != "last"}, TO_REDACT)
            for summary in (coordinator.data or {}).values()
        ],
    }
