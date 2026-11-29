"""Config flow: brand, country, manual OAuth login, vehicles. Also reauth and options.

Nothing with side effects happens while a form is merely shown: the one-time
OAuth code is exchanged exactly once, when the user submits it.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .api import (
    ApiError,
    AuthError,
    BrandConfig,
    StellantisClient,
    Tokens,
    build_brand_config,
    extract_oauth_code,
)
from .brands import brand_label, load_brands
from .const import (
    CONF_BRAND,
    CONF_COUNTRY,
    CONF_LIVE_POSITION,
    CONF_SCAN_INTERVAL,
    CONF_SHOW_MAP,
    CONF_SHOW_PANEL,
    CONF_STORE_LOCATIONS,
    CONF_TOKENS,
    CONF_VEHICLES,
    DEFAULT_LIVE_POSITION,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SHOW_MAP,
    DEFAULT_SHOW_PANEL,
    DEFAULT_STORE_LOCATIONS,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

CONF_CODE = "code"
CONF_SELECTED = "vehicles"


def _vehicle_summary(vehicle: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": vehicle["id"],
        "vin": vehicle.get("vin", ""),
        "motorization": vehicle.get("motorization", ""),
        "brand": vehicle.get("brand", ""),
    }


def _vehicle_label(vehicle: dict[str, Any]) -> str:
    vin = vehicle.get("vin") or vehicle["id"]
    kind = f" ({vehicle['motorization']})" if vehicle.get("motorization") else ""
    return f"{vin[-6:]}{kind}"


class StellantisTripsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._brands: dict[str, Any] = {}
        self._brand: str | None = None
        self._country: str | None = None
        self._config: BrandConfig | None = None
        self._tokens: Tokens | None = None
        self._vehicles: list[dict[str, Any]] = []

    async def _ensure_brands(self) -> None:
        if not self._brands:
            self._brands = await self.hass.async_add_executor_job(load_brands)

    def _link_placeholders(self) -> dict[str, str]:
        assert self._config is not None
        return {"link": self._config.authorize_url, "app": brand_label(self._config.brand)}

    async def _exchange(self, raw: str) -> str | None:
        """Exchange the pasted code. Returns an error key or ``None``."""
        assert self._config is not None
        code = extract_oauth_code(raw)
        if code is None:
            return "invalid_code"
        client = StellantisClient(async_get_clientsession(self.hass), self._config)
        try:
            self._tokens = await client.async_exchange_code(code)
        except AuthError:
            return "invalid_code"
        except ApiError:
            return "cannot_connect"
        return None

    # -- new account -------------------------------------------------------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self._ensure_brands()
        if user_input is not None:
            self._brand = user_input[CONF_BRAND]
            return await self.async_step_country()
        options = [SelectOptionDict(value=b, label=brand_label(b)) for b in sorted(self._brands)]
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_BRAND): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
                    )
                }
            ),
        )

    async def async_step_country(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._brand is not None
        if user_input is not None:
            self._country = user_input[CONF_COUNTRY]
            self._config = build_brand_config(self._brands, self._brand, self._country)
            return await self.async_step_code()
        countries = sorted(self._brands[self._brand]["configs"])
        return self.async_show_form(
            step_id="country",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_COUNTRY, default="NL" if "NL" in countries else countries[0]
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[SelectOptionDict(value=c, label=c) for c in countries],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_code(
        self, user_input: dict[str, Any] | None = None, errors: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            error = await self._exchange(user_input[CONF_CODE])
            if error is None:
                return await self._after_login()
            errors = {CONF_CODE: error}
        return self.async_show_form(
            step_id="code",
            data_schema=vol.Schema({vol.Required(CONF_CODE): TextSelector()}),
            description_placeholders=self._link_placeholders(),
            errors=errors,
        )

    async def _after_login(self) -> ConfigFlowResult:
        assert self._config is not None and self._tokens is not None
        client = StellantisClient(async_get_clientsession(self.hass), self._config, self._tokens)
        try:
            vehicles = await client.async_get_vehicles()
        except AuthError:
            return await self.async_step_code(errors={CONF_CODE: "invalid_code"})
        except ApiError:
            return await self.async_step_code(errors={CONF_CODE: "cannot_connect"})
        if not vehicles:
            return self.async_abort(reason="no_vehicles")
        self._vehicles = [_vehicle_summary(v) for v in vehicles]
        if len(self._vehicles) == 1:
            return await self._create(self._vehicles)
        return await self.async_step_vehicles()

    async def async_step_vehicles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            chosen = [v for v in self._vehicles if v["id"] in user_input[CONF_SELECTED]]
            if chosen:
                return await self._create(chosen)
        return self.async_show_form(
            step_id="vehicles",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SELECTED, default=[v["id"] for v in self._vehicles]
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=v["id"], label=_vehicle_label(v))
                                for v in self._vehicles
                            ],
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )

    async def _create(self, vehicles: list[dict[str, Any]]) -> ConfigFlowResult:
        assert self._tokens is not None and self._brand and self._country
        first = sorted(v["vin"] or v["id"] for v in vehicles)[0]
        await self.async_set_unique_id(f"{self._brand}_{self._country}_{first}")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=f"{brand_label(self._brand)} {first[-6:]}",
            data={
                CONF_BRAND: self._brand,
                CONF_COUNTRY: self._country,
                CONF_TOKENS: self._tokens.to_dict(),
                CONF_VEHICLES: vehicles,
            },
        )

    # -- reauth --------------------------------------------------------------

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        await self._ensure_brands()
        self._config = build_brand_config(
            self._brands, entry_data[CONF_BRAND], entry_data[CONF_COUNTRY]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] | None = None
        if user_input is not None:
            error = await self._exchange(user_input[CONF_CODE])
            if error is None:
                assert self._tokens is not None
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(),
                    data_updates={CONF_TOKENS: self._tokens.to_dict()},
                )
            errors = {CONF_CODE: error}
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_CODE): TextSelector()}),
            description_placeholders=self._link_placeholders(),
            errors=errors,
        )

    # -- options -------------------------------------------------------------

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlowHandler:
        return OptionsFlowHandler()


class OptionsFlowHandler(OptionsFlowWithReload):
    """Step 1: interval, coordinates, panel. Step 2 (only with coordinates): map and position."""

    def __init__(self) -> None:
        self._first: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_SCAN_INTERVAL] = int(user_input[CONF_SCAN_INTERVAL])
            self._first = user_input
            if user_input[CONF_STORE_LOCATIONS]:
                return await self.async_step_location()
            # Without coordinates the map and the live position have nothing to work with.
            return self.async_create_entry(
                data={**user_input, CONF_SHOW_MAP: False, CONF_LIVE_POSITION: False}
            )
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=5,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="min",
                        )
                    ),
                    vol.Required(
                        CONF_STORE_LOCATIONS,
                        default=options.get(CONF_STORE_LOCATIONS, DEFAULT_STORE_LOCATIONS),
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_SHOW_PANEL,
                        default=options.get(CONF_SHOW_PANEL, DEFAULT_SHOW_PANEL),
                    ): BooleanSelector(),
                }
            ),
        )

    async def async_step_location(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Only reached when coordinates are stored."""
        if user_input is not None:
            return self.async_create_entry(data={**self._first, **user_input})
        options = self.config_entry.options
        return self.async_show_form(
            step_id="location",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SHOW_MAP,
                        default=options.get(CONF_SHOW_MAP, DEFAULT_SHOW_MAP),
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_LIVE_POSITION,
                        default=options.get(CONF_LIVE_POSITION, DEFAULT_LIVE_POSITION),
                    ): BooleanSelector(),
                }
            ),
        )
