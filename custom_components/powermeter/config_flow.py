"""Configuration and reconfiguration for PowerMeter."""

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_API_KEY, CONF_NAME
from homeassistant.helpers import selector

from . import make_client
from .api import CannotConnect, InvalidData, RateLimited, normalize_base_url
from .const import (
    CLOUD_BASE_URL,
    CONF_BASE_URL,
    CONF_CONNECTION,
    CONF_GREEN_API_KEY,
    CONF_HAS_BATTERY,
    CONF_HOME_API_KEY,
    CONF_MODEL,
    CONF_SMARTKIT_PHASES,
    CONF_THREE_PHASE,
    CONNECTION_CLOUD,
    CONNECTION_LOCAL,
    DOMAIN,
    MODEL_ALIASES,
    MODELS,
    MODEL_SMARTKIT,
    MODEL_UNSPECIFIED,
    SMARTKIT_PHASE_SINGLE,
    SMARTKIT_PHASE_THREE,
)


def _schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    model = defaults.get(CONF_MODEL, MODEL_UNSPECIFIED)
    model = MODEL_ALIASES.get(model, model)
    if model not in MODELS:
        model = MODEL_UNSPECIFIED
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, "PowerMeter")): str,
            vol.Required(
                CONF_CONNECTION, default=defaults.get(CONF_CONNECTION, CONNECTION_CLOUD)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[CONNECTION_CLOUD, CONNECTION_LOCAL],
                    translation_key="connection",
                )
            ),
            vol.Required(CONF_MODEL, default=model):
                selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=list(MODELS),
                        translation_key="model",
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            vol.Optional(CONF_HAS_BATTERY, default=defaults.get(CONF_HAS_BATTERY, False)): bool,
        }
    )


class PowerMeterConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure one cloud asset or local device."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def _start(
        self, step: str, user_input: dict[str, Any] | None
    ) -> config_entries.ConfigFlowResult:
        entry = self._get_reconfigure_entry() if step == "reconfigure" else None
        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(user_input)
            try:
                if not data[CONF_NAME].strip():
                    raise ValueError("Empty name")
                data[CONF_NAME] = data[CONF_NAME].strip()
                if data[CONF_CONNECTION] not in (CONNECTION_CLOUD, CONNECTION_LOCAL):
                    raise ValueError("Invalid connection")
                model = data.get(CONF_MODEL, MODEL_UNSPECIFIED)
                if model not in MODELS:
                    raise ValueError("Invalid model")
                if model == MODEL_SMARTKIT and data[CONF_CONNECTION] != CONNECTION_CLOUD:
                    errors["base"] = "smartkit_cloud_required"
                data[CONF_MODEL] = model
                data[CONF_THREE_PHASE] = (
                    entry.data.get(CONF_THREE_PHASE, False)
                    if entry
                    and (
                        model == MODEL_UNSPECIFIED
                        or (
                            model == MODEL_SMARTKIT
                            and entry.data.get(CONF_MODEL) == MODEL_SMARTKIT
                        )
                    )
                    else MODELS[model]
                )
                data[CONF_HAS_BATTERY] = data.get(CONF_HAS_BATTERY, False)
            except ValueError:
                errors["base"] = "invalid_input"
            else:
                if not errors:
                    self._data = data
                    if data[CONF_CONNECTION] == CONNECTION_CLOUD:
                        if model == MODEL_SMARTKIT:
                            return await self.async_step_smartkit()
                        return await self.async_step_cloud()
                    return await self.async_step_local()

        defaults = dict(entry.data) if entry else {}
        return self.async_show_form(step_id=step, data_schema=_schema(defaults), errors=errors)

    async def _connection_step(
        self, step: str, user_input: dict[str, Any] | None
    ) -> config_entries.ConfigFlowResult:
        entry = self._get_reconfigure_entry() if self.source == config_entries.SOURCE_RECONFIGURE else None
        errors: dict[str, str] = {}
        if step == "smartkit":
            schema = vol.Schema(
                {
                    vol.Required(
                        CONF_SMARTKIT_PHASES,
                        default=(
                            SMARTKIT_PHASE_THREE
                            if self._data.get(CONF_THREE_PHASE)
                            else SMARTKIT_PHASE_SINGLE
                        ),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[SMARTKIT_PHASE_SINGLE, SMARTKIT_PHASE_THREE],
                            translation_key="smartkit_phases",
                        )
                    ),
                    vol.Required(CONF_HOME_API_KEY): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                    vol.Required(CONF_GREEN_API_KEY): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            )
        elif step == CONNECTION_CLOUD:
            schema = vol.Schema({
                vol.Optional(CONF_API_KEY): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                )
            })
        else:
            current_url = (
                entry.data.get(CONF_BASE_URL, "")
                if entry and entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL
                else ""
            )
            schema = vol.Schema({vol.Required(CONF_BASE_URL, default=current_url): str})

        if user_input is not None:
            data = dict(self._data)
            if step == "smartkit":
                phases = user_input.get(CONF_SMARTKIT_PHASES)
                home_key = user_input.get(CONF_HOME_API_KEY, "").strip()
                green_key = user_input.get(CONF_GREEN_API_KEY, "").strip()
                if phases not in (SMARTKIT_PHASE_SINGLE, SMARTKIT_PHASE_THREE):
                    errors["base"] = "invalid_input"
                if not home_key:
                    errors[CONF_HOME_API_KEY] = "key_required"
                if not green_key:
                    errors[CONF_GREEN_API_KEY] = "key_required"
                if not errors and home_key == green_key:
                    errors["base"] = "same_smartkit_key"
                if not errors:
                    data[CONF_THREE_PHASE] = phases == SMARTKIT_PHASE_THREE
                    data[CONF_HOME_API_KEY] = home_key
                    data[CONF_GREEN_API_KEY] = green_key
                    data[CONF_BASE_URL] = CLOUD_BASE_URL
            elif step == CONNECTION_CLOUD:
                key = user_input.get(CONF_API_KEY, "").strip()
                if not key:
                    errors[CONF_API_KEY] = "key_required"
                else:
                    data[CONF_API_KEY] = key
                    data[CONF_BASE_URL] = CLOUD_BASE_URL
            else:
                try:
                    data[CONF_BASE_URL] = normalize_base_url(
                        user_input[CONF_BASE_URL], CONNECTION_LOCAL
                    )
                except ValueError:
                    errors["base"] = "invalid_input"

            if not errors:
                for existing in self._async_current_entries():
                    if entry and existing.entry_id == entry.entry_id:
                        continue
                    if step == CONNECTION_LOCAL:
                        duplicate = (
                            existing.data.get(CONF_CONNECTION) == CONNECTION_LOCAL
                            and existing.data.get(CONF_BASE_URL) == data[CONF_BASE_URL]
                        )
                    elif step == "smartkit":
                        existing_pair = {
                            existing.data.get(CONF_HOME_API_KEY),
                            existing.data.get(CONF_GREEN_API_KEY),
                        }
                        new_pair = {data[CONF_HOME_API_KEY], data[CONF_GREEN_API_KEY]}
                        duplicate = (
                            existing.data.get(CONF_CONNECTION) == CONNECTION_CLOUD
                            and existing.data.get(CONF_MODEL) == MODEL_SMARTKIT
                            and existing_pair == new_pair
                        )
                    elif step == CONNECTION_CLOUD:
                        duplicate = (
                            existing.data.get(CONF_CONNECTION) == CONNECTION_CLOUD
                            and existing.data.get(CONF_API_KEY) == data[CONF_API_KEY]
                        )
                    else:
                        duplicate = False
                    if duplicate:
                        return self.async_abort(reason="already_configured")
                try:
                    await make_client(self.hass, data).async_get_measurement()
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except RateLimited:
                    errors["base"] = "rate_limited"
                except InvalidData:
                    errors["base"] = "no_data"
                else:
                    if entry:
                        return self.async_update_reload_and_abort(
                            entry, data=data, title=data[CONF_NAME]
                        )
                    return self.async_create_entry(title=data[CONF_NAME], data=data)

        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._start("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._start("reconfigure", user_input)

    async def async_step_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._connection_step(CONNECTION_CLOUD, user_input)

    async def async_step_smartkit(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._connection_step("smartkit", user_input)

    async def async_step_local(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._connection_step(CONNECTION_LOCAL, user_input)
