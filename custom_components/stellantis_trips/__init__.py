"""Stellantis Trips: trip history of Peugeot, Citroën, DS, Opel and Vauxhall cars."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import StellantisClient, Tokens, build_brand_config
from .brands import load_brands
from .const import (
    CONF_BRAND,
    CONF_COUNTRY,
    CONF_SHOW_PANEL,
    CONF_TOKENS,
    DEFAULT_SHOW_PANEL,
    DOMAIN,
    SERVICE_REFRESH,
)
from .coordinator import TripsCoordinator
from .panel import async_register_panel, async_remove_panel

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.CALENDAR, Platform.DEVICE_TRACKER]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type StellantisTripsConfigEntry = ConfigEntry[TripsCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration-level services."""

    async def _refresh(call: ServiceCall) -> None:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            if call.data["full"]:
                await entry.runtime_data.async_refresh_full()
            else:
                await entry.runtime_data.async_request_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        _refresh,
        schema=vol.Schema({vol.Optional("full", default=False): cv.boolean}),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: StellantisTripsConfigEntry) -> bool:
    """Set up one account."""
    brands = await hass.async_add_executor_job(load_brands)
    config = build_brand_config(brands, entry.data[CONF_BRAND], entry.data[CONF_COUNTRY])

    async def _save_tokens(tokens: Tokens) -> None:
        # Stellantis rotates the refresh token on every refresh: persist at once.
        # (No update listener on purpose, so this does not reload the entry.)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_TOKENS: tokens.to_dict()}
        )

    client = StellantisClient(
        async_get_clientsession(hass),
        config,
        Tokens.from_dict(entry.data[CONF_TOKENS]),
        on_tokens=_save_tokens,
    )
    coordinator = TripsCoordinator(hass, entry, client)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if entry.options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL):
        await async_register_panel(
            hass, "Ritten" if hass.config.language.startswith("nl") else "Trips"
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: StellantisTripsConfigEntry) -> bool:
    """Unload an account."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        # keep the panel while another loaded account still wants it
        others = [
            e
            for e in hass.config_entries.async_loaded_entries(DOMAIN)
            if e.entry_id != entry.entry_id and e.options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL)
        ]
        if not others:
            async_remove_panel(hass)
    return unloaded
