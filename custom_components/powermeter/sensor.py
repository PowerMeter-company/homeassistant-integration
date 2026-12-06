"""PowerMeter instantaneous power sensor."""

from typing import Literal

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PowerMeterCoordinator
from .api import Measurement, SmartKitMeasurement
from .const import (
    CONF_HAS_BATTERY,
    CONF_GREEN_API_KEY,
    CONF_HOME_API_KEY,
    CONF_MODEL,
    CONF_THREE_PHASE,
    DOMAIN,
    MODEL_ONE,
    MODEL_SMARTKIT,
)

PowerField = Literal["power", "powera", "powerb", "powerc"]
SmartKitSource = Literal["home", "green", "grid_import", "grid_export"]
OneSource = Literal["one_grid_import", "one_grid_export"]
SensorSource = SmartKitSource | OneSource


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the sensor for this entry."""
    model = entry.data.get(CONF_MODEL)
    if model == MODEL_ONE:
        fields: tuple[PowerField, ...] = (
            "powera",
            "powerc",
        )
    elif (
        model == MODEL_SMARTKIT
        and entry.data.get(CONF_HOME_API_KEY)
        and entry.data.get(CONF_GREEN_API_KEY)
    ):
        fields = ("powera", "powerc")
    elif entry.data.get(CONF_THREE_PHASE, False):
        fields = ("power", "powera", "powerb", "powerc")
    else:
        fields = ("power",)
    entities: list[SensorEntity] = [
        PowerMeterPowerSensor(entry.runtime_data, entry, field) for field in fields
    ]
    entities.extend(
        PowerMeterEnergySensor(entry.runtime_data, entry, field) for field in fields
    )
    if model == MODEL_ONE:
        one_sources: tuple[OneSource, ...] = ("one_grid_import", "one_grid_export")
        for source in one_sources:
            entities.extend(
                (
                    PowerMeterPowerSensor(entry.runtime_data, entry, "power", source),
                    PowerMeterEnergySensor(entry.runtime_data, entry, "power", source),
                )
            )
    if (
        model == MODEL_SMARTKIT
        and entry.data.get(CONF_HOME_API_KEY)
        and entry.data.get(CONF_GREEN_API_KEY)
    ):
        sources: tuple[SmartKitSource, ...] = ("home", "green", "grid_import", "grid_export")
        for source in sources:
            source_fields: tuple[PowerField, ...] = (
                ("power",) if source in ("home", "green") else ()
            )
            if entry.data.get(CONF_THREE_PHASE, False):
                source_fields += ("powera", "powerb", "powerc")
            for field in source_fields:
                entities.extend(
                    (
                        PowerMeterPowerSensor(entry.runtime_data, entry, field, source),
                        PowerMeterEnergySensor(entry.runtime_data, entry, field, source),
                    )
                )
    if entry.data.get(CONF_HAS_BATTERY, False):
        entities.append(PowerMeterBatterySensor(entry.runtime_data, entry))
    async_add_entities(entities)


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="PowerMeter",
        model="SmartKit" if entry.data.get(CONF_MODEL) == MODEL_SMARTKIT else None,
    )


def _source_measurement(
    measurement: Measurement, source: SensorSource | None
) -> Measurement:
    if source is None or source in ("one_grid_import", "one_grid_export"):
        return measurement
    if not isinstance(measurement, SmartKitMeasurement):
        raise TypeError("SmartKit sensors require paired asset measurements")
    return {
        "home": measurement.home,
        "green": measurement.green,
        "grid_import": measurement.grid_import,
        "grid_export": measurement.grid_export,
    }[source]


def _measurement_power(
    measurement: Measurement, field: PowerField, source: SensorSource | None
) -> float | None:
    if source in ("one_grid_import", "one_grid_export"):
        if measurement.powera is None or measurement.powerc is None:
            return None
        balance = measurement.powera - measurement.powerc
        return max(balance if source == "one_grid_import" else -balance, 0.0)
    return getattr(measurement, field)


def _source_translation_key(
    source: SensorSource, field: PowerField, *, energy: bool = False
) -> str:
    base = {
        "home": "demand",
        "green": "production",
        "grid_import": "grid_import",
        "grid_export": "grid_export",
        "one_grid_import": "grid_import",
        "one_grid_export": "grid_export",
    }[source]
    phase = {"power": "", "powera": "_f1", "powerb": "_f2", "powerc": "_f3"}[field]
    return f"{base}{'_energy' if energy else ''}{phase}"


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
        field: PowerField,
        source: SensorSource | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._field = field
        self._source = source
        model = entry.data.get(CONF_MODEL)
        if source is not None:
            self._attr_translation_key = _source_translation_key(source, field)
        elif model == MODEL_ONE:
            self._attr_translation_key = {
                "powera": "consumption",
                "powerc": "production",
            }.get(field, field)
        elif (
            model == MODEL_SMARTKIT
            and entry.data.get(CONF_HOME_API_KEY)
            and entry.data.get(CONF_GREEN_API_KEY)
        ):
            self._attr_translation_key = {
                "powera": "grid_import",
                "powerc": "grid_export",
            }.get(field, "consumption")
        elif model == MODEL_SMARTKIT and field == "power":
            self._attr_translation_key = "consumption"
        else:
            self._attr_translation_key = field
        key = f"{source}_{field}" if source else field
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = _device_info(entry)

    @property
    def available(self) -> bool:
        """Report unavailable phase data separately from the total."""
        return super().available and self.native_value is not None

    @property
    def native_value(self) -> float | None:
        """Return the last validated power in watts."""
        measurement = _source_measurement(self.coordinator.data, self._source)
        return _measurement_power(measurement, self._field, self._source)


class PowerMeterEnergySensor(CoordinatorEntity[PowerMeterCoordinator], RestoreSensor):
    """Energy accumulated by integrating reported power measurements."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 3

    def __init__(
        self,
        coordinator: PowerMeterCoordinator,
        entry: ConfigEntry,
        field: PowerField,
        source: SensorSource | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._field = field
        self._source = source
        model = entry.data.get(CONF_MODEL)
        if source is not None:
            self._attr_translation_key = _source_translation_key(source, field, energy=True)
        elif model == MODEL_ONE:
            self._attr_translation_key = {
                "powera": "consumption_energy",
                "powerc": "production_energy",
            }.get(field, field.replace("power", "energy"))
        elif (
            model == MODEL_SMARTKIT
            and entry.data.get(CONF_HOME_API_KEY)
            and entry.data.get(CONF_GREEN_API_KEY)
        ):
            self._attr_translation_key = {
                "powera": "grid_import_energy",
                "powerc": "grid_export_energy",
            }.get(field, "consumption_energy")
        elif model == MODEL_SMARTKIT and field == "power":
            self._attr_translation_key = "consumption_energy"
        else:
            self._attr_translation_key = field.replace("power", "energy")
        key = f"{source}_{field}" if source else field
        self._attr_unique_id = f"{entry.entry_id}_{key.replace('power', 'energy')}"
        self._attr_device_info = _device_info(entry)
        self._energy = 0.0
        self._has_value = False
        self._last_power: float | None = None
        self._last_timestamp: float | None = None

    @property
    def available(self) -> bool:
        """Keep the cumulative value available across temporary outages."""
        return self._has_value

    @property
    def native_value(self) -> float:
        """Return accumulated energy in kWh."""
        return self._energy

    async def async_added_to_hass(self) -> None:
        """Restore accumulated energy and start from the current sample."""
        if (last_data := await self.async_get_last_sensor_data()) is not None:
            self._energy = float(last_data.native_value)
            self._has_value = True
        measurement = _source_measurement(self.coordinator.data, self._source)
        self._last_power = _measurement_power(measurement, self._field, self._source)
        self._has_value = self._has_value or self._last_power is not None
        self._last_timestamp = measurement.timestamp
        await super().async_added_to_hass()

    def _handle_coordinator_update(self) -> None:
        """Integrate power over the time between valid coordinator samples."""
        if self.coordinator.last_update_success:
            measurement = _source_measurement(self.coordinator.data, self._source)
            power = _measurement_power(measurement, self._field, self._source)
            if power is None:
                self._last_power = None
            else:
                self._has_value = True
                if self._last_power is not None and self._last_timestamp is not None:
                    elapsed = measurement.timestamp - self._last_timestamp
                    if elapsed > 0:
                        self._energy += (
                            (self._last_power + power) * elapsed / 2 / 3_600_000
                        )
                self._last_power = power
            self._last_timestamp = measurement.timestamp
        super()._handle_coordinator_update()


class PowerMeterBatterySensor(CoordinatorEntity[PowerMeterCoordinator], SensorEntity):
    """Battery percentage."""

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
