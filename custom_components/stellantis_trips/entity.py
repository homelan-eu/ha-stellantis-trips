"""Shared base entity."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .brands import brand_label
from .const import CONF_BRAND, DOMAIN
from .coordinator import TripsCoordinator


class TripsEntity(CoordinatorEntity[TripsCoordinator]):
    """One entity belonging to one vehicle."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TripsCoordinator, vehicle: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._vehicle_id: str = vehicle["id"]
        ident = vehicle.get("vin") or vehicle["id"]
        self._ident = ident
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, ident)},
            manufacturer=brand_label(coordinator.config_entry.data[CONF_BRAND]),
            model=vehicle.get("motorization") or None,
            name=f"{brand_label(coordinator.config_entry.data[CONF_BRAND])} {ident[-6:]}",
        )

    @property
    def available(self) -> bool:
        """Stay available while we hold data: a failed poll must not hide history."""
        return self._vehicle_id in (self.coordinator.data or {})

    @property
    def _summary(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self._vehicle_id, {})
