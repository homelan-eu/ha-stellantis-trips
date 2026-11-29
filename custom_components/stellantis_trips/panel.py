"""Sidebar panel "Trips": serves the web component and the data command."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

from .brands import brand_label
from .const import (
    CONF_BRAND,
    CONF_SHOW_MAP,
    CONF_STORE_LOCATIONS,
    DEFAULT_SHOW_MAP,
    DEFAULT_STORE_LOCATIONS,
    DOMAIN,
)
from .trips import annotate_ends, sorted_trips

PANEL_URL_PATH = "stellantis-trips"
PANEL_WEBCOMPONENT = "stellantis-trips-panel"
STATIC_URL = f"/{DOMAIN}_static"
FRONTEND_DIR = Path(__file__).parent / "frontend"
VERSION = json.loads((Path(__file__).parent / "manifest.json").read_text())["version"]
DATA_PANEL = f"{DOMAIN}_panel_registered"
DATA_ASSETS = f"{DOMAIN}_assets_registered"


def _vehicle_rows(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every vehicle of every loaded account, with its stored trips."""
    rows: list[dict[str, Any]] = []
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        coordinator = entry.runtime_data
        label = brand_label(entry.data[CONF_BRAND])
        for vehicle in coordinator.vehicles:
            ident = vehicle.get("vin") or vehicle["id"]
            rows.append(
                {
                    "id": vehicle["id"],
                    "name": f"{label} {ident[-6:]}",
                    "trips": annotate_ends(
                        sorted_trips(coordinator.trips.get(vehicle["id"], {})),
                        coordinator.live_positions.get(vehicle["id"]),
                    ),
                }
            )
    return rows


def _map_enabled(hass: HomeAssistant) -> bool:
    """The map needs the map option and stored coordinates, on at least one account."""
    return any(
        e.options.get(CONF_SHOW_MAP, DEFAULT_SHOW_MAP)
        and e.options.get(CONF_STORE_LOCATIONS, DEFAULT_STORE_LOCATIONS)
        for e in hass.config_entries.async_loaded_entries(DOMAIN)
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_trips"})
@callback
def ws_get_trips(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return all stored trips (never VINs or tokens)."""
    connection.send_result(
        msg["id"], {"vehicles": _vehicle_rows(hass), "show_map": _map_enabled(hass)}
    )


async def async_register_panel(hass: HomeAssistant, title: str) -> None:
    """Register websocket command, static files and the sidebar entry (once)."""
    if hass.data.get(DATA_PANEL):
        return
    hass.data[DATA_PANEL] = True
    if not hass.data.get(DATA_ASSETS):  # these cannot be unregistered, so only once
        hass.data[DATA_ASSETS] = True
        websocket_api.async_register_command(hass, ws_get_trips)
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(FRONTEND_DIR), cache_headers=False)]
        )
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name=PANEL_WEBCOMPONENT,
        frontend_url_path=PANEL_URL_PATH,
        module_url=f"{STATIC_URL}/{PANEL_WEBCOMPONENT}.js?v={VERSION}",
        sidebar_title=title,
        sidebar_icon="mdi:car-clock",
        require_admin=False,
        config={},
    )


@callback
def async_remove_panel(hass: HomeAssistant) -> None:
    """Remove the sidebar entry when the last account is unloaded."""
    if hass.data.pop(DATA_PANEL, None):
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
