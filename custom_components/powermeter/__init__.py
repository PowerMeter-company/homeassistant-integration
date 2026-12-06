"""PowerMeter integration."""

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    CloudRequestGate,
    Measurement,
    PowerMeterClient,
    PowerMeterError,
    RateLimited,
    SmartKitClient,
)
from .const import (
    CLOUD_BASE_URL,
    CONF_BASE_URL,
    CONF_CONNECTION,
    CONF_GREEN_API_KEY,
    CONF_HAS_BATTERY,
    CONF_HOME_API_KEY,
    CONF_MODEL,
    CONF_THREE_PHASE,
    CONNECTION_CLOUD,
    DOMAIN,
    MODEL_ONE,
    MODEL_SMARTKIT,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]


def get_cloud_gate(hass: HomeAssistant) -> CloudRequestGate:
    """Share a gate across all entries, including configuration flows."""
    return hass.data.setdefault(DOMAIN, {}).setdefault("cloud_gate", CloudRequestGate())


def make_client(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> PowerMeterClient | SmartKitClient:
    """Create a client for an entry or a configuration flow."""
    session = async_get_clientsession(hass)
    gate = get_cloud_gate(hass)
    if (
        data.get(CONF_MODEL) == MODEL_SMARTKIT
        and data.get(CONF_HOME_API_KEY)
        and data.get(CONF_GREEN_API_KEY)
    ):
        return SmartKitClient(
            PowerMeterClient(
                session, CLOUD_BASE_URL, CONNECTION_CLOUD, data[CONF_HOME_API_KEY], gate
            ),
            PowerMeterClient(
                session, CLOUD_BASE_URL, CONNECTION_CLOUD, data[CONF_GREEN_API_KEY], gate
            ),
            data.get(CONF_THREE_PHASE, False),
        )
    return PowerMeterClient(
        session,
        CLOUD_BASE_URL if data[CONF_CONNECTION] == CONNECTION_CLOUD else data[CONF_BASE_URL],
        data[CONF_CONNECTION],
        data.get(CONF_API_KEY),
        gate,
    )


class PowerMeterCoordinator(DataUpdateCoordinator[Measurement]):
    """Coordinate polling for one asset or local device."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=UPDATE_INTERVAL
        )
        self.client = make_client(hass, entry.data)
        self._entry_title = entry.title
        self._three_phase = entry.data.get(CONF_THREE_PHASE, False)
        self._one = entry.data.get(CONF_MODEL) == MODEL_ONE
        self._smartkit = (
            entry.data.get(CONF_MODEL) == MODEL_SMARTKIT
            and bool(entry.data.get(CONF_HOME_API_KEY))
            and bool(entry.data.get(CONF_GREEN_API_KEY))
        )
        self._battery = entry.data.get(CONF_HAS_BATTERY, False)
        self._missing_phases: set[str] = set()

    async def _async_update_data(self) -> Measurement:
        try:
            measurement = await self.client.async_get_measurement()
            fields = ()
            if self._smartkit:
                fields = ("powera", "powerc")
            elif self._three_phase:
                fields = ("powera", "powerb", "powerc")
            elif self._one:
                fields = ("powera", "powerc")
            if self._battery:
                fields += ("battery",)
            if fields:
                missing = {field for field in fields if getattr(measurement, field) is None}
                for phase in sorted(missing - self._missing_phases):
                    _LOGGER.warning(
                        "PowerMeter %s: %s is missing or invalid", self._entry_title, phase
                    )
                for phase in sorted(self._missing_phases - missing):
                    _LOGGER.info(
                        "PowerMeter %s: %s is available again", self._entry_title, phase
                    )
                self._missing_phases = missing
            return measurement
        except RateLimited as err:
            raise UpdateFailed(str(err), retry_after=err.retry_after) from None
        except PowerMeterError as err:
            raise UpdateFailed(str(err)) from None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one PowerMeter configuration entry."""
    coordinator = PowerMeterCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the entry and its sensor."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
