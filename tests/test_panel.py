"""Tests for the sidebar panel: registration, assets and the websocket command."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from test_integration import VIN, make_entry, recent_trip, setup_entry

from custom_components.stellantis_trips import const
from custom_components.stellantis_trips.const import DOMAIN
from custom_components.stellantis_trips.panel import (
    FRONTEND_DIR,
    PANEL_URL_PATH,
    async_register_panel,
)

PKG = Path(__file__).resolve().parents[1] / "custom_components/stellantis_trips"


async def test_panel_registered_with_title_and_icon(hass: HomeAssistant) -> None:
    hass.config.language = "nl"
    await setup_entry(hass, make_entry(), [recent_trip(1, 5)])
    panel = hass.data[frontend.DATA_PANELS][PANEL_URL_PATH]
    assert panel.sidebar_title == "Ritten"
    assert panel.sidebar_icon == "mdi:car-clock"
    assert panel.require_admin is False
    assert panel.config["_panel_custom"]["name"] == "stellantis-trips-panel"
    url = panel.config["_panel_custom"]["module_url"]
    manifest = json.loads((PKG / "manifest.json").read_text())
    assert url.endswith(f"/stellantis-trips-panel.js?v={manifest['version']}")


async def test_panel_title_defaults_to_english(hass: HomeAssistant) -> None:
    await setup_entry(hass, make_entry(), [recent_trip(1, 5)])
    assert hass.data[frontend.DATA_PANELS][PANEL_URL_PATH].sidebar_title == "Trips"


async def test_panel_removed_on_unload_and_returns_on_reload(hass: HomeAssistant) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [recent_trip(1, 5)])
    assert PANEL_URL_PATH in hass.data[frontend.DATA_PANELS]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert PANEL_URL_PATH not in hass.data[frontend.DATA_PANELS]
    await setup_entry_again(hass, entry)
    assert PANEL_URL_PATH in hass.data[frontend.DATA_PANELS]


async def setup_entry_again(hass: HomeAssistant, entry) -> None:
    with patch(
        "custom_components.stellantis_trips.api.StellantisClient.async_get_trips",
        new=AsyncMock(return_value=[recent_trip(1, 5)]),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


async def test_websocket_returns_all_trips_without_secrets(
    hass: HomeAssistant, hass_ws_client
) -> None:
    trips = [recent_trip(n, 100 - n * 10) for n in range(1, 6)]
    await setup_entry(hass, make_entry(), trips)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/get_trips"})
    msg = await client.receive_json()
    assert msg["success"]
    (vehicle,) = msg["result"]["vehicles"]
    assert vehicle["name"] == f"Opel {VIN[-6:]}"
    assert len(vehicle["trips"]) == 5
    starts = [t["started_at"] for t in vehicle["trips"]]
    assert starts == sorted(starts)
    assert {"distance_km", "energy_wh", "consumption_kwh_100km", "duration_s"} <= set(
        vehicle["trips"][0]
    )
    blob = str(msg)
    assert VIN not in blob and "REFRESH" not in blob and "ACCESS" not in blob


async def test_websocket_without_entries_returns_empty(hass: HomeAssistant, hass_ws_client) -> None:
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "websocket_api", {})
    await async_register_panel(hass, "Trips")
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/get_trips"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"] == {"vehicles": [], "show_map": False}


def test_frontend_files_and_icons_exist() -> None:
    assert (FRONTEND_DIR / "stellantis-trips-panel.js").is_file()
    assert (FRONTEND_DIR / "trips-logic.js").is_file()
    for name in ("icon.png", "icon@2x.png"):
        data = (PKG / "brand" / name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
    # PNG width/height live in the IHDR chunk
    for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
        data = (PKG / "brand" / name).read_bytes()
        assert int.from_bytes(data[16:20], "big") == size == int.from_bytes(data[20:24], "big")


def test_panel_imports_its_logic_module_by_relative_path() -> None:
    source = (FRONTEND_DIR / "stellantis-trips-panel.js").read_text()
    assert "import(`./trips-logic.js${VERSION}`)" in source  # relative, versioned


async def test_panel_can_be_switched_off_and_on(hass: HomeAssistant) -> None:
    entry = make_entry(show_panel=False)
    await setup_entry(hass, entry, [recent_trip(1, 5)])
    assert PANEL_URL_PATH not in hass.data[frontend.DATA_PANELS]

    async def set_option(value: bool) -> None:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        with patch(
            "custom_components.stellantis_trips.api.StellantisClient.async_get_trips",
            new=AsyncMock(return_value=[recent_trip(1, 5)]),
        ):
            await hass.config_entries.options.async_configure(
                result["flow_id"],
                {"scan_interval": 30, "store_locations": False, "show_panel": value},
            )
            await hass.async_block_till_done()

    await set_option(True)
    assert PANEL_URL_PATH in hass.data[frontend.DATA_PANELS]
    await set_option(False)
    assert PANEL_URL_PATH not in hass.data[frontend.DATA_PANELS]


async def _ws_result(hass: HomeAssistant, hass_ws_client):
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/get_trips"})
    return (await client.receive_json())["result"]


async def test_map_is_off_by_default_and_needs_locations(
    hass: HomeAssistant, hass_ws_client
) -> None:
    await setup_entry(hass, make_entry(), [recent_trip(1, 5)])
    assert (await _ws_result(hass, hass_ws_client))["show_map"] is False


async def test_map_on_without_locations_stays_off(hass: HomeAssistant, hass_ws_client) -> None:
    await setup_entry(hass, make_entry(show_map=True), [recent_trip(1, 5)])
    assert (await _ws_result(hass, hass_ws_client))["show_map"] is False


async def test_map_on_with_locations_is_enabled_and_coordinates_are_sent(
    hass: HomeAssistant, hass_ws_client
) -> None:
    await setup_entry(hass, make_entry(show_map=True, store_locations=True), [recent_trip(1, 5)])
    result = await _ws_result(hass, hass_ws_client)
    assert result["show_map"] is True
    trip = result["vehicles"][0]["trips"][0]
    assert (trip["start_lat"], trip["stop_lon"]) == (52.3731, 4.9003)


def test_defaults_are_private() -> None:
    assert const.DEFAULT_SHOW_MAP is False
    assert const.DEFAULT_STORE_LOCATIONS is False


async def test_websocket_adds_derived_end_points(hass: HomeAssistant, hass_ws_client) -> None:
    first, second = recent_trip(1, 30), recent_trip(2, 5)
    # the API "ended" the first trip where it started, but the second one started elsewhere
    first["stopPosition"] = first["startPosition"]
    second["startPosition"] = {"geometry": {"type": "Point", "coordinates": [5.1214, 52.0907]}}
    await setup_entry(hass, make_entry(store_locations=True), [first, second])
    result = await _ws_result(hass, hass_ws_client)
    one, two = result["vehicles"][0]["trips"]
    assert (one["end_lat"], one["end_lon"], one["end_source"]) == (52.0907, 5.1214, "next_start")
    assert one["stop_lat"] == one["start_lat"]  # raw data is still there
    assert two["end_source"] == "reported"


async def test_websocket_newest_trip_ends_at_live_position(
    hass: HomeAssistant, hass_ws_client
) -> None:
    live = {"latitude": 51.92, "longitude": 4.486, "at": None, "source": "live"}
    entry = make_entry(store_locations=True, live_position=True)
    entry.add_to_hass(hass)
    client_path = "custom_components.stellantis_trips.api.StellantisClient"
    with (
        patch(f"{client_path}.async_get_trips", new=AsyncMock(return_value=[recent_trip(1, 5)])),
        patch(f"{client_path}.async_get_position", new=AsyncMock(return_value=live)),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    (trip,) = (await _ws_result(hass, hass_ws_client))["vehicles"][0]["trips"]
    assert (trip["end_lat"], trip["end_lon"], trip["end_source"]) == (51.92, 4.486, "live")
