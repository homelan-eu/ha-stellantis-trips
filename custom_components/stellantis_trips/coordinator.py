"""Coordinator: fetches new trips, keeps the full history in storage."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ApiError, AuthError, RateLimitError, StellantisClient
from .const import (
    CONF_LIVE_POSITION,
    CONF_SCAN_INTERVAL,
    CONF_STORE_LOCATIONS,
    CONF_VEHICLES,
    DEFAULT_LIVE_POSITION,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STORE_LOCATIONS,
    DOMAIN,
    OVERLAP_DAYS,
    STORAGE_VERSION,
)
from .trips import TripStore, latest_started, merge_trips, normalize_trip, summarize

_LOGGER = logging.getLogger(__name__)


class TripsCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Polls the trips endpoint; ``data`` maps vehicle id -> summary."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: StellantisClient) -> None:
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=minutes),
        )
        self.client = client
        self.vehicles: list[dict[str, Any]] = entry.data[CONF_VEHICLES]
        self.trips: dict[str, TripStore] = {}
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._full_refresh = False
        self.live_positions: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        """Load the stored history (call before the first refresh)."""
        stored = await self._store.async_load()
        if stored:
            self.trips = stored.get("trips", {})

    def _data_to_save(self) -> dict[str, Any]:
        return {"trips": self.trips}

    async def async_refresh_full(self) -> None:
        """Re-read the complete history from the API on the next update."""
        self._full_refresh = True
        await self.async_request_refresh()

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        store_locations = self.config_entry.options.get(
            CONF_STORE_LOCATIONS, DEFAULT_STORE_LOCATIONS
        )
        changed = False
        try:
            for vehicle in self.vehicles:
                vehicle_id = vehicle["id"]
                store = self.trips.setdefault(vehicle_id, {})
                since = None
                newest = latest_started(store)
                if newest is not None and not self._full_refresh:
                    since = newest - timedelta(days=OVERLAP_DAYS)
                raw = await self.client.async_get_trips(vehicle_id, since)
                incoming = [
                    trip
                    for trip in (normalize_trip(r, store_locations) for r in raw)
                    if trip is not None
                ]
                added, updated = merge_trips(store, incoming)
                if added or updated:
                    changed = True
                    _LOGGER.debug(
                        "Vehicle %s: %s new, %s updated trips",
                        vehicle.get("vin", "?")[-6:],
                        added,
                        updated,
                    )
            self._full_refresh = False
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except RateLimitError as err:
            raise UpdateFailed("Rate limited by the Stellantis API, will retry") from err
        except ApiError as err:
            raise UpdateFailed(str(err)) from err
        finally:
            if changed:
                self._store.async_delay_save(self._data_to_save, 10)
        await self._async_update_live_positions(store_locations)
        now = datetime.now(UTC)
        return {
            vid: {
                **summarize(store, now, self.live_positions.get(vid)),
                "last_success_at": now,
            }
            for vid, store in self.trips.items()
        }

    async def _async_update_live_positions(self, store_locations: bool) -> None:
        """Optional extra call per vehicle. A failure here never fails the trip update."""
        wanted = store_locations and self.config_entry.options.get(
            CONF_LIVE_POSITION, DEFAULT_LIVE_POSITION
        )
        if not wanted:
            self.live_positions = {}
            return
        for vehicle in self.vehicles:
            try:
                position = await self.client.async_get_position(vehicle["id"])
            except AuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except (RateLimitError, ApiError) as err:
                _LOGGER.debug("Could not read the current position: %s", err)
                continue  # keep the previous live position, if any
            if position:
                # the API does not always say when the position was reported: use "seen now"
                position["at"] = position["at"] or datetime.now(UTC).isoformat()
                self.live_positions[vehicle["id"]] = position
            else:
                self.live_positions.pop(vehicle["id"], None)
