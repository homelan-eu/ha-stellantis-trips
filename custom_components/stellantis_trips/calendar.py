"""A calendar per vehicle: every trip is an event, so history is browsable."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import voluptuous as vol
from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import StellantisTripsConfigEntry
from .entity import TripsEntity
from .trips import event_fields, sorted_trips, trip_window, trips_between

PARALLEL_UPDATES = 0
SERVICE_GET_TRIPS = "get_trips"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: StellantisTripsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the trip calendars."""
    coordinator = entry.runtime_data
    async_add_entities(TripCalendar(coordinator, vehicle) for vehicle in coordinator.vehicles)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_GET_TRIPS,
        {
            vol.Optional("start_date_time"): cv.datetime,
            vol.Optional("end_date_time"): cv.datetime,
            vol.Optional("limit", default=100): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=5000)
            ),
        },
        "async_get_trips",
        supports_response=SupportsResponse.ONLY,
    )


def _to_event(trip: dict[str, Any]) -> CalendarEvent:
    start, end = trip_window(trip)
    summary, description = event_fields(trip)
    return CalendarEvent(
        start=start, end=end, summary=summary, description=description or None, uid=trip["id"]
    )


class TripCalendar(TripsEntity, CalendarEntity):
    """Trips of one vehicle as calendar events."""

    _attr_translation_key = "trips"

    def __init__(self, coordinator, vehicle) -> None:
        super().__init__(coordinator, vehicle)
        self._attr_unique_id = f"{self._ident}_trips_calendar"

    @property
    def _store(self) -> dict[str, dict[str, Any]]:
        return self.coordinator.trips.get(self._vehicle_id, {})

    @property
    def event(self) -> CalendarEvent | None:
        """The most recent trip."""
        trips = sorted_trips(self._store)
        return _to_event(trips[-1]) if trips else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        return [_to_event(t) for t in trips_between(self._store, start_date, end_date)]

    async def async_get_trips(
        self,
        start_date_time: datetime | None = None,
        end_date_time: datetime | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Service: return stored trips (newest last) as plain data."""
        start = (
            dt_util.as_utc(start_date_time)
            if start_date_time
            else datetime.min.replace(tzinfo=dt_util.UTC)
        )
        end = dt_util.as_utc(end_date_time) if end_date_time else dt_util.utcnow()
        trips = trips_between(self._store, start, end)
        return {"trips": trips[-limit:]}
