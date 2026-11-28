"""Configuration and reconfiguration for PowerMeter."""

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_API_KEY, CONF_NAME
from homeassistant.helpers import selector

from . import make_client
from .api import CannotConnect, InvalidData, RateLimited, normalize_base_url
from .const import (
    CONF_BASE_URL,
    CONF_CONNECTION,
    CONF_HAS_BATTERY,
    CONF_MODEL,
    CONF_THREE_PHASE,
    CONNECTION_CLOUD,
    CONNECTION_LOCAL,
    DOMAIN,
    MODEL_ALIASES,
    MODELS,
    MODEL_UNSPECIFIED,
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
            vol.Required(CONF_BASE_URL, default=defaults.get(CONF_BASE_URL, "")): str,
            vol.Required(CONF_MODEL, default=model):
                selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=list(MODELS),
                        translation_key="model",
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            vol.Optional(CONF_HAS_BATTERY, default=defaults.get(CONF_HAS_BATTERY, False)): bool,
            vol.Optional(CONF_API_KEY): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
        }
    )


class PowerMeterConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure one cloud asset or local device."""

    VERSION = 1

    async def _handle(
        self, step: str, user_input: dict[str, Any] | None
    ) -> config_entries.ConfigFlowResult:
        entry = self._get_reconfigure_entry() if step == "reconfigure" else None
        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(user_input)
            try:
                data[CONF_BASE_URL] = normalize_base_url(
                    data[CONF_BASE_URL], data[CONF_CONNECTION]
                )
                if not data[CONF_NAME].strip():
                    raise ValueError("Empty name")
                data[CONF_NAME] = data[CONF_NAME].strip()
                model = data.get(CONF_MODEL, MODEL_UNSPECIFIED)
                if model not in MODELS:
                    raise ValueError("Invalid model")
                data[CONF_MODEL] = model
                data[CONF_THREE_PHASE] = (
                    entry.data.get(CONF_THREE_PHASE, False)
                    if model == MODEL_UNSPECIFIED and entry
                    else MODELS[model]
                )
                data[CONF_HAS_BATTERY] = data.get(CONF_HAS_BATTERY, False)
                if data[CONF_CONNECTION] == CONNECTION_CLOUD:
                    key = data.get(CONF_API_KEY, "").strip()
                    if not key:
                        errors[CONF_API_KEY] = "key_required"
                    else:
                        data[CONF_API_KEY] = key
                else:
                    data.pop(CONF_API_KEY, None)
            except ValueError:
                errors["base"] = "invalid_input"

            if not errors:
                for existing in self._async_current_entries():
                    if entry and existing.entry_id == entry.entry_id:
                        continue
                    if (
                        existing.data.get(CONF_CONNECTION) == data[CONF_CONNECTION]
                        and existing.data.get(CONF_BASE_URL) == data[CONF_BASE_URL]
                        and (
                            data[CONF_CONNECTION] == CONNECTION_LOCAL
                            or existing.data.get(CONF_API_KEY) == data.get(CONF_API_KEY)
                        )
                    ):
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

        defaults = dict(entry.data) if entry else {}
        defaults.pop(CONF_API_KEY, None)
        return self.async_show_form(step_id=step, data_schema=_schema(defaults), errors=errors)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._handle("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._handle("reconfigure", user_input)
