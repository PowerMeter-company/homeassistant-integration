"""PowerMeter instantaneous power sensor."""

from typing import Literal

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PowerMeterCoordinator
from .const import (
    CONF_CONNECTION,
    CONF_HAS_BATTERY,
    CONF_THREE_PHASE,
    CONNECTION_LOCAL,
    DOMAIN,
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the sensor for this entry."""
    fields: tuple[Literal["power", "powera", "powerb", "powerc"], ...] = ("power",)
    if entry.data.get(CONF_THREE_PHASE, False):
        fields += ("powera", "powerb", "powerc")
    entities: list[SensorEntity] = [
        PowerMeterPowerSensor(entry.runtime_data, entry, field) for field in fields
    ]
    if entry.data.get(CONF_HAS_BATTERY, False) and entry.data[CONF_CONNECTION] == CONNECTION_LOCAL:
        entities.append(PowerMeterBatterySensor(entry.runtime_data, entry))
    async_add_entities(entities)


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="PowerMeter",
    )


class PowerMeterPowerSensor(CoordinatorEntity[PowerMeterCoordinator], SensorEntity):
    """Instantaneous total or phase power reported by one PowerMeter."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    def __init__(
        self,
        coordinator: PowerMeterCoordinator,
        entry: ConfigEntry,
        field: Literal["power", "powera", "powerb", "powerc"],
    ) -> None:
        super().__init__(coordinator)
        self._field = field
        self._attr_translation_key = field
        self._attr_unique_id = f"{entry.entry_id}_{field}"
        self._attr_device_info = _device_info(entry)

    @property
    def available(self) -> bool:
        """Report unavailable phase data separately from the total."""
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> float | None:
        """Return the last validated power in watts."""
        return getattr(self.coordinator.data, self._field)


class PowerMeterBatterySensor(CoordinatorEntity[PowerMeterCoordinator], SensorEntity):
    """Local battery percentage."""

    _attr_has_entity_name = True
    _attr_translation_key = "battery"
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, coordinator: PowerMeterCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_battery"
        self._attr_device_info = _device_info(entry)

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.battery
