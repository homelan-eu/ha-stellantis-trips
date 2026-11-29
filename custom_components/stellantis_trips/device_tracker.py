"""A tracker per vehicle with the last known position (end of the newest trip)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import StellantisTripsConfigEntry
from .coordinator import TripsCoordinator
from .entity import TripsEntity
from .trips import parse_dt

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: StellantisTripsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the position trackers."""
    coordinator = entry.runtime_data
    async_add_entities(PositionTracker(coordinator, vehicle) for vehicle in coordinator.vehicles)


class PositionTracker(TripsEntity, TrackerEntity):
    """Not live: the position is where the newest stored trip ended."""

    _attr_translation_key = "position"
    _attr_icon = "mdi:car-clock"

    def __init__(self, coordinator: TripsCoordinator, vehicle: dict[str, Any]) -> None:
        super().__init__(coordinator, vehicle)
        self._attr_unique_id = f"{self._ident}_position"

    @property
    def source_type(self) -> SourceType:
        return SourceType.GPS

    @property
    def latitude(self) -> float | None:
        position = self._summary.get("position")
        return position["latitude"] if position else None

    @property
    def longitude(self) -> float | None:
        position = self._summary.get("position")
        return position["longitude"] if position else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        position = self._summary.get("position")
        if not position:
            return {}
        at: datetime | None = parse_dt(position.get("at"))
        return {
            "position_source": position["source"],  # "live" or "last_trip"
            "position_at": at.isoformat() if at else None,
        }
