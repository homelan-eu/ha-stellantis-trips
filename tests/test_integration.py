"""Home Assistant level tests: flows, setup, entities, services, storage."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from support import raw_trip

from custom_components.stellantis_trips.api import ApiError, AuthError, Tokens
from custom_components.stellantis_trips.const import (
    CONF_BRAND,
    CONF_COUNTRY,
    CONF_SCAN_INTERVAL,
    CONF_STORE_LOCATIONS,
    CONF_TOKENS,
    CONF_VEHICLES,
    DOMAIN,
)
from custom_components.stellantis_trips.diagnostics import async_get_config_entry_diagnostics

CLIENT = "custom_components.stellantis_trips.api.StellantisClient"
VIN = "VXKTEST0000012345"
VEHICLE = {"id": "veh-hash-1", "vin": VIN, "motorization": "Electric", "brand": "Opel"}
LINK = "mymopsdk://oauth2redirect/nl?code=11111111-2222-3333-4444-555555555555&scope=openid%20profile%20email&state="
NOW = datetime.now(UTC)


def fresh_tokens() -> Tokens:
    return Tokens("ACCESS", "REFRESH", NOW + timedelta(hours=10))


def recent_trip(n: int, hours_ago: int, **over: Any) -> dict[str, Any]:
    start = NOW - timedelta(hours=hours_ago)
    return raw_trip(
        n,
        startedAt=start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        stoppedAt=(start + timedelta(minutes=18)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        updatedAt=(start + timedelta(minutes=19)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        **over,
    )


def make_entry(**options: Any) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"MyOpel_NL_{VIN}",
        title="Opel 012345",
        data={
            CONF_BRAND: "MyOpel",
            CONF_COUNTRY: "NL",
            CONF_TOKENS: fresh_tokens().to_dict(),
            CONF_VEHICLES: [VEHICLE],
        },
        options=options,
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry, trips: list[dict[str, Any]]):
    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=trips)) as get_trips:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return get_trips


def entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    registry = er.async_get(hass)
    found = registry.async_get_entity_id(platform, DOMAIN, f"{VIN}_{key}")
    assert found, f"{platform} {key} not registered"
    return found


# --- config flow --------------------------------------------------------------


async def _to_code_step(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"brand": "MyOpel"})
    assert result["step_id"] == "country"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"country": "NL"})
    assert result["step_id"] == "code"
    assert "idpcvs.opel.com/am/oauth2/authorize" in result["description_placeholders"]["link"]
    return result


async def test_full_flow_single_vehicle(hass: HomeAssistant) -> None:
    result = await _to_code_step(hass)
    exchange = AsyncMock(return_value=fresh_tokens())
    with (
        patch(f"{CLIENT}.async_exchange_code", new=exchange),
        patch(f"{CLIENT}.async_get_vehicles", new=AsyncMock(return_value=[VEHICLE])),
        patch("custom_components.stellantis_trips.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": LINK})
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Opel 012345"
    assert result["data"][CONF_BRAND] == "MyOpel"
    assert result["data"][CONF_TOKENS]["refresh_token"] == "REFRESH"
    assert result["data"][CONF_VEHICLES][0]["vin"] == VIN
    # the code is single-use: it must be exchanged exactly once, and cleaned up
    exchange.assert_awaited_once_with("11111111-2222-3333-4444-555555555555")


async def test_showing_forms_never_exchanges_the_code(hass: HomeAssistant) -> None:
    exchange = AsyncMock(return_value=fresh_tokens())
    with patch(f"{CLIENT}.async_exchange_code", new=exchange):
        result = await _to_code_step(hass)
        # asking for the current step again (a "peek") must not burn the code
        again = await hass.config_entries.flow.async_configure(result["flow_id"])
        assert again["step_id"] == "code"
    exchange.assert_not_awaited()


@pytest.mark.parametrize(
    ("raised", "pasted", "expected"),
    [
        (AuthError("used"), LINK, "invalid_code"),
        (ApiError("down"), LINK, "cannot_connect"),
        (None, "not a code!", "invalid_code"),
    ],
)
async def test_flow_code_errors_then_recovers(
    hass: HomeAssistant, raised, pasted, expected
) -> None:
    result = await _to_code_step(hass)
    exchange = AsyncMock(side_effect=raised) if raised else AsyncMock()
    with patch(f"{CLIENT}.async_exchange_code", new=exchange):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": pasted})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "code"
    assert result["errors"] == {"code": expected}

    with (
        patch(f"{CLIENT}.async_exchange_code", new=AsyncMock(return_value=fresh_tokens())),
        patch(f"{CLIENT}.async_get_vehicles", new=AsyncMock(return_value=[VEHICLE])),
        patch("custom_components.stellantis_trips.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": LINK})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_flow_multiple_vehicles_choose_subset(hass: HomeAssistant) -> None:
    second = {"id": "veh-hash-2", "vin": "VXKTEST0000099999", "motorization": "Thermic"}
    result = await _to_code_step(hass)
    with (
        patch(f"{CLIENT}.async_exchange_code", new=AsyncMock(return_value=fresh_tokens())),
        patch(f"{CLIENT}.async_get_vehicles", new=AsyncMock(return_value=[VEHICLE, second])),
        patch("custom_components.stellantis_trips.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": LINK})
        assert result["step_id"] == "vehicles"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"vehicles": ["veh-hash-2"]}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert [v["id"] for v in result["data"][CONF_VEHICLES]] == ["veh-hash-2"]


async def test_flow_no_vehicles_aborts(hass: HomeAssistant) -> None:
    result = await _to_code_step(hass)
    with (
        patch(f"{CLIENT}.async_exchange_code", new=AsyncMock(return_value=fresh_tokens())),
        patch(f"{CLIENT}.async_get_vehicles", new=AsyncMock(return_value=[])),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": LINK})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "no_vehicles"


async def test_flow_same_account_twice_aborts(hass: HomeAssistant) -> None:
    make_entry().add_to_hass(hass)
    result = await _to_code_step(hass)
    with (
        patch(f"{CLIENT}.async_exchange_code", new=AsyncMock(return_value=fresh_tokens())),
        patch(f"{CLIENT}.async_get_vehicles", new=AsyncMock(return_value=[VEHICLE])),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": LINK})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


# --- setup, sensors, calendar -------------------------------------------------


async def test_setup_creates_entities_with_correct_values(hass: HomeAssistant) -> None:
    entry = make_entry()
    trips = [
        recent_trip(1, 30),
        recent_trip(2, 5, energyConsumptions=[{"type": "Electric", "consumption": 2980.0}]),
    ]
    await setup_entry(hass, entry, trips)
    assert entry.state is ConfigEntryState.LOADED

    assert hass.states.get(entity_id(hass, "sensor", "trips_total")).state == "2"
    assert hass.states.get(entity_id(hass, "sensor", "distance_30d")).state == "33.8"
    last = hass.states.get(entity_id(hass, "sensor", "last_trip_distance"))
    assert last.state == "16.9"
    assert last.attributes["energy_kwh"] == pytest.approx(2.98)
    assert last.attributes["duration_min"] == 18
    # 2.98 kWh over 16.9 km
    assert float(
        hass.states.get(entity_id(hass, "sensor", "last_trip_consumption")).state
    ) == pytest.approx(17.6, abs=0.1)
    # 30-day average uses both trips: (3.28 + 2.98) / 33.8 * 100
    assert float(
        hass.states.get(entity_id(hass, "sensor", "consumption_30d")).state
    ) == pytest.approx(18.5, abs=0.1)


async def test_calendar_get_events_and_get_trips_service(hass: HomeAssistant) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [recent_trip(1, 30), recent_trip(2, 5)])
    calendar = entity_id(hass, "calendar", "trips_calendar")

    result = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": calendar,
            "start_date_time": (NOW - timedelta(days=3)).isoformat(),
            "end_date_time": (NOW + timedelta(days=1)).isoformat(),
        },
        blocking=True,
        return_response=True,
    )
    events = result[calendar]["events"]
    assert len(events) == 2
    assert events[0]["summary"] == "16.9 km · 3.3 kWh"
    assert "Consumption" in events[0]["description"]

    # only the newer trip falls in a short window
    result = await hass.services.async_call(
        DOMAIN,
        "get_trips",
        {"entity_id": calendar, "start_date_time": (NOW - timedelta(hours=10)).isoformat()},
        blocking=True,
        return_response=True,
    )
    trips = result[calendar]["trips"]
    assert [t["id"] for t in trips] == ["trip-002"]
    assert trips[0]["distance_km"] == 16.9


@pytest.mark.parametrize(("enabled", "expected"), [(False, False), (True, True)])
async def test_locations_only_stored_when_enabled(hass: HomeAssistant, enabled, expected) -> None:
    entry = make_entry(**{CONF_STORE_LOCATIONS: enabled})
    await setup_entry(hass, entry, [recent_trip(1, 5)])
    calendar = entity_id(hass, "calendar", "trips_calendar")
    result = await hass.services.async_call(
        DOMAIN, "get_trips", {"entity_id": calendar}, blocking=True, return_response=True
    )
    trip = result[calendar]["trips"][0]
    assert ("start_lat" in trip) is expected
    if expected:
        assert (trip["start_lat"], trip["start_lon"]) == (52.3731, 4.8926)


# --- incremental fetching, storage, tokens -----------------------------------


async def test_incremental_refresh_reads_only_recent_trips(hass: HomeAssistant) -> None:
    entry = make_entry()
    get_trips = await setup_entry(hass, entry, [recent_trip(1, 30)])
    assert get_trips.await_args.args[1] is None  # first run: whole history

    with patch(
        f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=[recent_trip(2, 1)])
    ) as second:
        async_fire_time_changed(hass, NOW + timedelta(minutes=45))
        await hass.async_block_till_done()
    since = second.await_args.args[1]
    expected = NOW - timedelta(hours=30) - timedelta(days=2)
    assert abs((since - expected).total_seconds()) < 5
    assert hass.states.get(entity_id(hass, "sensor", "trips_total")).state == "2"


async def test_full_refresh_service_rereads_everything(hass: HomeAssistant) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [recent_trip(1, 30)])
    with patch(
        f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=[recent_trip(1, 30)])
    ) as call:
        await hass.services.async_call(DOMAIN, "refresh", {"full": True}, blocking=True)
        await hass.async_block_till_done()
    assert call.await_args.args[1] is None


async def test_history_survives_a_restart_from_storage(hass: HomeAssistant, hass_storage) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [recent_trip(1, 30), recent_trip(2, 5)])
    coordinator = entry.runtime_data
    await coordinator._store.async_save(coordinator._data_to_save())  # what delayed-save does

    assert await hass.config_entries.async_unload(entry.entry_id)
    # the API now knows nothing new, yet the stored history must still be there
    with patch(f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=[])):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, "sensor", "trips_total")).state == "2"


async def test_rotated_tokens_are_saved_without_reloading(hass: HomeAssistant) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [])
    coordinator = entry.runtime_data
    await coordinator.client._on_tokens(
        Tokens("NEW-ACCESS", "NEW-REFRESH", NOW + timedelta(hours=12))
    )
    await hass.async_block_till_done()
    assert entry.data[CONF_TOKENS]["refresh_token"] == "NEW-REFRESH"
    # a reload would have built a new coordinator
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is coordinator


# --- failures: reauth and temporary errors -------------------------------------


async def test_auth_failure_starts_reauth_and_reauth_recovers(hass: HomeAssistant) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.async_get_trips", new=AsyncMock(side_effect=AuthError("rejected"))):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert len(flows) == 1 and flows[0]["context"]["source"] == config_entries.SOURCE_REAUTH

    exchange = AsyncMock(return_value=Tokens("A2", "R2", NOW + timedelta(hours=12)))
    with (
        patch(f"{CLIENT}.async_exchange_code", new=exchange),
        patch(f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=[recent_trip(1, 5)])),
    ):
        result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {"code": LINK})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKENS]["refresh_token"] == "R2"
    assert entry.state is ConfigEntryState.LOADED
    exchange.assert_awaited_once()


async def test_temporary_api_error_retries_setup(hass: HomeAssistant) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.async_get_trips", new=AsyncMock(side_effect=ApiError("503"))):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_error_after_setup_keeps_old_data(hass: HomeAssistant) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [recent_trip(1, 5)])
    with patch(f"{CLIENT}.async_get_trips", new=AsyncMock(side_effect=ApiError("503"))):
        async_fire_time_changed(hass, NOW + timedelta(minutes=45))
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    # history stays visible, and the diagnostic sensor tells how fresh it is
    assert hass.states.get(entity_id(hass, "sensor", "trips_total")).state == "1"
    assert hass.states.get(entity_id(hass, "calendar", "trips_calendar")).state != "unavailable"
    assert hass.states.get(entity_id(hass, "sensor", "last_update")).state != "unavailable"
    assert entry.runtime_data.last_update_success is False


# --- options -------------------------------------------------------------------


async def test_options_flow_changes_interval_and_reloads(hass: HomeAssistant) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [])
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    with patch(f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=[])):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_SCAN_INTERVAL: 60, CONF_STORE_LOCATIONS: False, "show_panel": True},
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SCAN_INTERVAL] == 60
    assert entry.runtime_data.update_interval == timedelta(minutes=60)


async def test_diagnostics_hide_secrets(hass: HomeAssistant) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [recent_trip(1, 5)])
    text = str(await async_get_config_entry_diagnostics(hass, entry))
    for secret in ("ACCESS", "REFRESH", VIN, "veh-hash-1"):
        assert secret not in text


async def test_enabling_locations_backfills_old_trips_with_full_refresh(
    hass: HomeAssistant,
) -> None:
    entry = make_entry()
    old = recent_trip(1, 24 * 20)  # 20 days old: outside the 2-day overlap
    new = recent_trip(2, 3)
    everything = [old, new]

    async def api(_client, vehicle_id, since=None):
        """Like the real API: only trips from `since` on."""
        if since is None:
            return everything
        return [t for t in everything if t["startedAt"] >= since.strftime("%Y-%m-%dT%H:%M:%SZ")]

    def trips_of_entry():
        return entry.runtime_data.trips["veh-hash-1"]

    entry.add_to_hass(hass)
    with patch(f"{CLIENT}.async_get_trips", new=api):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert "start_lat" not in trips_of_entry()["trip-001"]
        coordinator = entry.runtime_data
        await coordinator._store.async_save(coordinator._data_to_save())  # as after 10 s
        hass.config_entries.async_update_entry(entry, options={CONF_STORE_LOCATIONS: True})
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        # an ordinary refresh only touches recent trips ...
        assert "start_lat" not in trips_of_entry()["trip-001"]
        assert "start_lat" in trips_of_entry()["trip-002"]
        # ... a full refresh fills in the old ones too
        await hass.services.async_call(DOMAIN, "refresh", {"full": True}, blocking=True)
        await hass.async_block_till_done()
        assert trips_of_entry()["trip-001"]["start_lat"] == 52.3731


async def test_position_tracker_uses_where_the_next_trip_started(hass: HomeAssistant) -> None:
    older = recent_trip(1, 30)
    newer = recent_trip(2, 5)
    newer["stopPosition"] = {"geometry": {"type": "Point", "coordinates": [4.3113, 52.0799]}}
    newest = recent_trip(3, 1)  # no stop point at all; it started at the default 52.3731 / 4.8926
    del newest["stopPosition"]
    await setup_entry(hass, make_entry(**{CONF_STORE_LOCATIONS: True}), [older, newer, newest])
    state = hass.states.get(entity_id(hass, "device_tracker", "position"))
    # the newest trip has no usable end, so the end of the trip before it counts: where the
    # newest trip started (the API's own stop of that earlier trip is not trusted over this)
    assert (state.attributes["latitude"], state.attributes["longitude"]) == (52.3731, 4.8926)
    assert state.attributes["source_type"] == "gps"
    assert state.attributes["position_source"] == "last_trip"
    assert state.attributes["position_at"]


async def test_position_tracker_has_no_position_when_locations_are_off(hass: HomeAssistant) -> None:
    await setup_entry(hass, make_entry(), [recent_trip(1, 5)])
    state = hass.states.get(entity_id(hass, "device_tracker", "position"))
    assert state.state == "unknown"
    assert "latitude" not in state.attributes


async def test_diagnostics_hide_position(hass: HomeAssistant) -> None:
    entry = make_entry(**{CONF_STORE_LOCATIONS: True})
    await setup_entry(hass, entry, [recent_trip(1, 5)])
    text = str(await async_get_config_entry_diagnostics(hass, entry))
    assert "52.3791" not in text and "4.9003" not in text


LIVE = {"latitude": 51.92, "longitude": 4.486, "at": "2026-11-29T16:20:00+00:00", "source": "live"}


async def _setup_with_position(hass: HomeAssistant, options: dict, position):
    entry = make_entry(**options)
    entry.add_to_hass(hass)
    with (
        patch(f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=[recent_trip(1, 5)])),
        patch(f"{CLIENT}.async_get_position", new=position) as call,
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry, call


async def test_live_position_is_off_by_default_and_makes_no_extra_call(hass: HomeAssistant) -> None:
    _, call = await _setup_with_position(
        hass, {CONF_STORE_LOCATIONS: True}, AsyncMock(return_value=LIVE)
    )
    call.assert_not_awaited()
    state = hass.states.get(entity_id(hass, "device_tracker", "position"))
    assert state.attributes["position_source"] == "last_trip"


async def test_live_position_needs_the_locations_option(hass: HomeAssistant) -> None:
    _, call = await _setup_with_position(
        hass, {"live_position": True}, AsyncMock(return_value=LIVE)
    )
    call.assert_not_awaited()


async def test_live_position_is_used_when_enabled(hass: HomeAssistant) -> None:
    _, call = await _setup_with_position(
        hass, {CONF_STORE_LOCATIONS: True, "live_position": True}, AsyncMock(return_value=LIVE)
    )
    call.assert_awaited_once()
    state = hass.states.get(entity_id(hass, "device_tracker", "position"))
    assert (state.attributes["latitude"], state.attributes["longitude"]) == (51.92, 4.486)
    assert state.attributes["position_source"] == "live"


async def test_live_position_failure_falls_back_and_does_not_fail_the_update(
    hass: HomeAssistant,
) -> None:
    entry, _ = await _setup_with_position(
        hass,
        {CONF_STORE_LOCATIONS: True, "live_position": True},
        AsyncMock(side_effect=ApiError("down")),
    )
    assert entry.state is ConfigEntryState.LOADED
    state = hass.states.get(entity_id(hass, "device_tracker", "position"))
    assert state.attributes["position_source"] == "last_trip"
    assert hass.states.get(entity_id(hass, "sensor", "trips_total")).state == "1"


async def test_live_position_auth_error_starts_reauth(hass: HomeAssistant) -> None:
    entry, _ = await _setup_with_position(
        hass,
        {CONF_STORE_LOCATIONS: True, "live_position": True},
        AsyncMock(side_effect=AuthError("no")),
    )
    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_options_flow_second_step_only_with_locations(hass: HomeAssistant) -> None:
    entry = make_entry()
    await setup_entry(hass, entry, [])
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_SCAN_INTERVAL: 30, CONF_STORE_LOCATIONS: True, "show_panel": True},
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "location"
    assert set(result["data_schema"].schema) == {"show_map", "live_position"}
    with patch(f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=[])):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"show_map": True, "live_position": True}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["show_map"] is True and entry.options["live_position"] is True


async def test_turning_locations_off_switches_map_and_live_position_off(
    hass: HomeAssistant,
) -> None:
    entry = make_entry(**{CONF_STORE_LOCATIONS: True, "show_map": True, "live_position": True})
    await setup_entry(hass, entry, [])
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with patch(f"{CLIENT}.async_get_trips", new=AsyncMock(return_value=[])):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_SCAN_INTERVAL: 30, CONF_STORE_LOCATIONS: False, "show_panel": True},
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY  # no second screen
    assert entry.options["show_map"] is False and entry.options["live_position"] is False
