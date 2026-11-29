"""Summary sensors per vehicle."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import StellantisTripsConfigEntry
from .entity import TripsEntity
from .trips import parse_dt

PARALLEL_UPDATES = 0
KWH_PER_100_KM = "kWh/100 km"


def _last(summary: dict[str, Any], key: str) -> Any:
    last = summary.get("last")
    return None if last is None else last.get(key)


def _last_end(summary: dict[str, Any]) -> datetime | None:
    last = summary.get("last")
    return None if last is None else parse_dt(last.get("stopped_at"))


def _last_attrs(summary: dict[str, Any]) -> dict[str, Any]:
    last = summary.get("last")
    if last is None:
        return {}
    duration = last.get("duration_s")
    attrs = {
        "started_at": last.get("started_at"),
        "stopped_at": last.get("stopped_at"),
        "duration_min": round(duration / 60) if duration else None,
        "energy_kwh": (last["energy_wh"] / 1000) if last.get("energy_wh") is not None else None,
        "consumption_kwh_100km": last.get("consumption_kwh_100km"),
        "average_speed_kmh": last.get("avg_speed_kmh"),
        "start_odometer_km": last.get("start_odometer_km"),
        "trip_complete": last.get("done"),
    }
    return {k: v for k, v in attrs.items() if v is not None}


@dataclass(frozen=True, kw_only=True)
class TripSensorDescription(SensorEntityDescription):
    """Sensor description with value and attribute accessors."""

    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


SENSORS: tuple[TripSensorDescription, ...] = (
    TripSensorDescription(
        key="last_trip_distance",
        translation_key="last_trip_distance",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=1,
        value_fn=lambda s: _last(s, "distance_km"),
        attrs_fn=_last_attrs,
    ),
    TripSensorDescription(
        key="last_trip_consumption",
        translation_key="last_trip_consumption",
        native_unit_of_measurement=KWH_PER_100_KM,
        suggested_display_precision=1,
        value_fn=lambda s: _last(s, "consumption_kwh_100km"),
    ),
    TripSensorDescription(
        key="last_trip_end",
        translation_key="last_trip_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_last_end,
    ),
    TripSensorDescription(
        key="distance_30d",
        translation_key="distance_30d",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda s: s.get("distance_30d_km"),
    ),
    TripSensorDescription(
        key="energy_30d",
        translation_key="energy_30d",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        # a rolling 30-day window is neither a total nor a measurement of
        # an energy meter, so no state class (HA rejects "measurement" here)
        suggested_display_precision=1,
        value_fn=lambda s: s.get("energy_30d_kwh"),
    ),
    TripSensorDescription(
        key="consumption_30d",
        translation_key="consumption_30d",
        native_unit_of_measurement=KWH_PER_100_KM,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda s: s.get("consumption_30d_kwh_100km"),
    ),
    TripSensorDescription(
        key="trips_30d",
        translation_key="trips_30d",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.get("trips_30d"),
    ),
    TripSensorDescription(
        key="trips_total",
        translation_key="trips_total",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda s: s.get("trips_total"),
    ),
    TripSensorDescription(
        key="last_update",
        translation_key="last_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.get("last_success_at"),
    ),
    TripSensorDescription(
        key="distance_total",
        translation_key="distance_total",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=0,
        value_fn=lambda s: s.get("distance_total_km"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: StellantisTripsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        TripSensor(coordinator, vehicle, description)
        for vehicle in coordinator.vehicles
        for description in SENSORS
    )


class TripSensor(TripsEntity, SensorEntity):
    """A summary value of one vehicle's trips."""

    entity_description: TripSensorDescription

    def __init__(self, coordinator, vehicle, description: TripSensorDescription) -> None:
        super().__init__(coordinator, vehicle)
        self.entity_description = description
        self._attr_unique_id = f"{self._ident}_{description.key}"

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self._summary)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self._summary) if fn else None
