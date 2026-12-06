"""Test configuration, reconfiguration, and the Home Assistant sensor."""

from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import async_get as async_get_device_registry
from homeassistant.helpers.entity_registry import async_get as async_get_entity_registry
from homeassistant.helpers.translation import async_get_translations
from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest

from custom_components.powermeter.api import InvalidData, Measurement
from custom_components.powermeter.const import (
    CONF_GREEN_API_KEY,
    CONF_HOME_API_KEY,
    CONF_SMARTKIT_PHASES,
    DOMAIN,
    SMARTKIT_PHASE_SINGLE,
    SMARTKIT_PHASE_THREE,
)

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

LOCAL = {
    "name": "Meter",
    "connection": "local",
    "base_url": "http://192.168.1.20",
}
CLOUD = {
    "name": "Meter",
    "connection": "cloud",
    "base_url": "https://example.com",
    "api_key": "test-key",
}


async def submit_flow(hass, flow, data):
    general = {
        key: value
        for key, value in data.items()
        if key in ("name", "connection", "model", "has_battery")
    }
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], user_input=general
    )
    step = "smartkit" if data.get("model") == "smartkit" else data["connection"]
    assert result["step_id"] == step
    if step == "smartkit":
        details = {
            CONF_HOME_API_KEY: data[CONF_HOME_API_KEY],
            CONF_GREEN_API_KEY: data[CONF_GREEN_API_KEY],
            CONF_SMARTKIT_PHASES: (
                SMARTKIT_PHASE_THREE
                if data.get("three_phase", False)
                else SMARTKIT_PHASE_SINGLE
            ),
        }
    elif data["connection"] == "cloud":
        details = {"api_key": data["api_key"]}
    else:
        details = {"base_url": data["base_url"]}
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input=details)


async def test_model_field_translations(hass: HomeAssistant):
    translations = await async_get_translations(hass, "it", "config", integrations={DOMAIN})
    for step in ("user", "reconfigure"):
        key = f"component.powermeter.config.step.{step}.data.model"
        assert translations[key] == "Modello PowerMeter"


@pytest.mark.parametrize(
    ("language", "cloud_label", "local_label"),
    [
        ("en", "External API key", "Device address"),
        ("it", "Chiave API esterna", "Indirizzo del dispositivo"),
    ],
)
async def test_connection_step_translations(hass, language, cloud_label, local_label):
    translations = await async_get_translations(hass, language, "config", integrations={DOMAIN})
    assert translations["component.powermeter.config.step.cloud.data.api_key"] == cloud_label
    assert translations["component.powermeter.config.step.local.data.base_url"] == local_label


@pytest.mark.parametrize(
    ("language", "home_label", "green_label", "phases_label"),
    [
        ("en", "HOME API key", "GREEN API key", "Phase configuration"),
        ("it", "Chiave API HOME", "Chiave API GREEN", "Configurazione delle fasi"),
    ],
)
async def test_smartkit_step_translations(
    hass, language, home_label, green_label, phases_label
):
    translations = await async_get_translations(hass, language, "config", integrations={DOMAIN})
    step = "component.powermeter.config.step.smartkit.data."
    assert translations[f"{step}home_api_key"] == home_label
    assert translations[f"{step}green_api_key"] == green_label
    assert translations[f"{step}smartkit_phases"] == phases_label


@pytest.mark.parametrize(
    ("language", "single_label", "three_phase_label"),
    [
        ("en", "Single-phase", "Three-phase"),
        ("it", "Monofase", "Trifase"),
    ],
)
async def test_smartkit_phase_selector_translations(
    hass, language, single_label, three_phase_label
):
    translations = await async_get_translations(hass, language, "selector", integrations={DOMAIN})
    prefix = "component.powermeter.selector.smartkit_phases.options."
    assert translations[f"{prefix}single"] == single_label
    assert translations[f"{prefix}three_phase"] == three_phase_label


async def test_dropdown_matches_visible_descriptions(hass: HomeAssistant):
    translations = await async_get_translations(hass, "it", "selector", integrations={DOMAIN})
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    schema = flow["data_schema"]
    model_field = next(key for key in schema.schema if key.schema == "model")
    options = schema.schema[model_field].config["options"]
    labels = {
        translations[f"component.powermeter.selector.model.options.{option}"]
        for option in options
        if option != "unspecified"
    }
    assert labels == {
        "SmartKit", "Home", "Green", "Home Trifase", "Green Trifase", "Professional XL",
        "Home Vision", "Green Vision", "Business", "Green Business", "Professional",
        "Green Professional", "ONE", "Trifase Domestico", "Tre Linee Separate",
        "Tre Linee Separate Green", "Trifase Domestico Green",
    }
    assert len(labels) == len(options) - 1


async def test_local_setup_and_unavailable(hass: HomeAssistant):
    entry = MockConfigEntry(domain=DOMAIN, title="Meter", data=LOCAL)
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(0, 1000),
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        state = hass.states.get("sensor.meter_power")
        assert state is not None
        assert state.state == "0"
        assert state.attributes["unit_of_measurement"] == "W"

        get_measurement.side_effect = InvalidData("Measurement timestamp is stale or invalid")
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_power").state == "unavailable"
        get_measurement.side_effect = None
        get_measurement.return_value = Measurement(42, 1000)
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_power").state == "42"
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_energy_sensors_integrate_total_and_channels(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Meter",
        data={**LOCAL, "model": "home_vision", "three_phase": True},
    )
    entry.add_to_hass(hass)
    sample = Measurement(1000, 1000, 400, 600, 0)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=sample,
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        get_measurement.return_value = Measurement(2000, 1030, 800, 400, 0)
        await entry.runtime_data.async_refresh()

        total = hass.states.get("sensor.meter_energy")
        phase_a = hass.states.get("sensor.meter_energy_f1")
        phase_b = hass.states.get("sensor.meter_energy_f2")
        assert total is not None
        assert phase_a is not None
        assert phase_b is not None
        assert total.attributes["unit_of_measurement"] == "kWh"
        assert total.attributes["device_class"] == "energy"
        assert total.attributes["state_class"] == "total"
        assert float(total.state) == pytest.approx(0.0125)
        assert float(phase_a.state) == pytest.approx(0.005)
        assert float(phase_b.state) == pytest.approx(0.0041667, abs=1e-6)

        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert float(hass.states.get("sensor.meter_energy").state) == pytest.approx(0.0125)


async def test_missing_channel_energy_waits_for_valid_sample(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Meter",
        data={**LOCAL, "model": "home_vision", "three_phase": True},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000, None, 10, 0),
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get("sensor.meter_energy_f1").state == "unavailable"

        get_measurement.return_value = Measurement(10, 1030, 0, 10, 0)
        await entry.runtime_data.async_refresh()
        assert float(hass.states.get("sensor.meter_energy_f1").state) == 0


@pytest.mark.parametrize("connection", [LOCAL, CLOUD], ids=["local", "cloud"])
async def test_one_grid_flows_and_energy(hass: HomeAssistant, connection):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Meter", data={**connection, "model": "one"}
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(0, 1000, 500, None, 200),
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert float(hass.states.get("sensor.meter_grid_import").state) == 300
        assert float(hass.states.get("sensor.meter_grid_export").state) == 0
        assert float(hass.states.get("sensor.meter_consumption").state) == 500
        assert float(hass.states.get("sensor.meter_production").state) == 200
        registry = async_get_entity_registry(hass)
        assert registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_powera"
        ) == "sensor.meter_consumption"
        assert registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_energyc"
        ) == "sensor.meter_energy_produced"

        get_measurement.return_value = Measurement(0, 1030, 100, None, 300)
        await entry.runtime_data.async_refresh()
        assert float(hass.states.get("sensor.meter_grid_import").state) == 0
        assert float(hass.states.get("sensor.meter_grid_export").state) == 200
        assert float(hass.states.get("sensor.meter_imported_energy").state) == pytest.approx(
            0.00125
        )
        assert float(hass.states.get("sensor.meter_exported_energy").state) == pytest.approx(
            0.0008333, abs=1e-6
        )

        get_measurement.return_value = Measurement(0, 1060, None, None, 300)
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_grid_import").state == "unavailable"
        assert hass.states.get("sensor.meter_grid_export").state == "unavailable"
        assert float(hass.states.get("sensor.meter_production").state) == 300

        get_measurement.return_value = Measurement(0, 1070, 100, None, None)
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_grid_import").state == "unavailable"
        assert hass.states.get("sensor.meter_grid_export").state == "unavailable"
        assert float(hass.states.get("sensor.meter_consumption").state) == 100

        get_measurement.return_value = Measurement(0, 1090, 0, None, 0)
        await entry.runtime_data.async_refresh()
        assert float(hass.states.get("sensor.meter_grid_import").state) == 0
        assert float(hass.states.get("sensor.meter_grid_export").state) == 0
        assert float(hass.states.get("sensor.meter_imported_energy").state) == pytest.approx(
            0.00125
        )
        assert float(hass.states.get("sensor.meter_exported_energy").state) == pytest.approx(
            0.0008333, abs=1e-6
        )

        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert float(hass.states.get("sensor.meter_imported_energy").state) == pytest.approx(
            0.00125
        )
        assert float(hass.states.get("sensor.meter_exported_energy").state) == pytest.approx(
            0.0008333, abs=1e-6
        )


async def test_one_grid_energy_waits_for_both_measurements(hass: HomeAssistant):
    entry = MockConfigEntry(domain=DOMAIN, title="Meter", data={**LOCAL, "model": "one"})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(0, 1000, 100, None, None),
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get("sensor.meter_grid_import").state == "unavailable"
        assert hass.states.get("sensor.meter_imported_energy").state == "unavailable"
        assert hass.states.get("sensor.meter_exported_energy").state == "unavailable"

        get_measurement.return_value = Measurement(0, 1030, 100, None, 100)
        await entry.runtime_data.async_refresh()
        assert float(hass.states.get("sensor.meter_grid_import").state) == 0
        assert float(hass.states.get("sensor.meter_imported_energy").state) == 0
        assert float(hass.states.get("sensor.meter_exported_energy").state) == 0


async def test_smartkit_model_and_consumption_entities(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Smartkit",
        data={**CLOUD, "model": "smartkit"},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(703, 1000),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get("sensor.smartkit_consumption").state == "703"
        assert float(hass.states.get("sensor.smartkit_energy_consumed").state) == 0
        device = async_get_device_registry(hass).async_get_device_by_identifier(
            (DOMAIN, entry.entry_id), entry.entry_id
        )
        assert device is not None
        assert device.model == "SmartKit"


async def test_smartkit_creates_import_export_and_energy_sensors(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="SmartKit",
        data={
            "name": "SmartKit",
            "connection": "cloud",
            "base_url": "https://api.powermeter.info",
            "model": "smartkit",
            CONF_HOME_API_KEY: "home-key",
            CONF_GREEN_API_KEY: "green-key",
        },
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        side_effect=[
            Measurement(500, 1000),
            Measurement(200, 1000),
            Measurement(100, 1030),
            Measurement(300, 1030),
        ],
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get("sensor.smartkit_grid_import").state == "300"
        assert float(hass.states.get("sensor.smartkit_grid_export").state) == 0
        assert float(hass.states.get("sensor.smartkit_demand").state) == 500
        assert float(hass.states.get("sensor.smartkit_production").state) == 200
        assert hass.states.get("sensor.smartkit_demand_f1") is None

        await entry.runtime_data.async_refresh()

        assert float(hass.states.get("sensor.smartkit_grid_import").state) == 0
        assert hass.states.get("sensor.smartkit_grid_export").state == "200"
        assert float(hass.states.get("sensor.smartkit_demand").state) == 100
        assert float(hass.states.get("sensor.smartkit_production").state) == 300
        assert float(hass.states.get("sensor.smartkit_energy_consumed").state) == pytest.approx(
            0.0025
        )
        assert float(hass.states.get("sensor.smartkit_energy_produced").state) == pytest.approx(
            0.0020833, abs=1e-6
        )
        assert float(hass.states.get("sensor.smartkit_imported_energy").state) == pytest.approx(
            0.00125
        )
        assert float(hass.states.get("sensor.smartkit_exported_energy").state) == pytest.approx(
            0.0008333, abs=1e-6
        )
        registry = async_get_entity_registry(hass)
        assert registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_powera"
        ) == "sensor.smartkit_grid_import"
        assert registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_energyc"
        ) == "sensor.smartkit_exported_energy"

        get_measurement.side_effect = [Measurement(100, 1030), Measurement(300, 1030)]
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        for name, expected in (
            ("energy_consumed", 0.0025),
            ("energy_produced", 0.0020833),
            ("imported_energy", 0.00125),
            ("exported_energy", 0.0008333),
        ):
            assert float(hass.states.get(f"sensor.smartkit_{name}").state) == pytest.approx(
                expected, abs=1e-6
            )


async def test_smartkit_three_phase_balances_phases_before_total(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="SmartKit",
        data={
            "name": "SmartKit",
            "connection": "cloud",
            "base_url": "https://api.powermeter.info",
            "model": "smartkit",
            "three_phase": True,
            CONF_HOME_API_KEY: "home-key",
            CONF_GREEN_API_KEY: "green-key",
        },
    )
    entry.add_to_hass(hass)
    home = Measurement(200, 1000, 100, 0, 100)
    green = Measurement(200, 1000, 100, 100, 0)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        side_effect=[
            home,
            green,
            Measurement(200, 1030, 100, 0, 100),
            Measurement(200, 1030, 100, 100, 0),
        ],
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert float(hass.states.get("sensor.smartkit_grid_import").state) == 100
        assert float(hass.states.get("sensor.smartkit_grid_export").state) == 100

        await entry.runtime_data.async_refresh()

        assert float(hass.states.get("sensor.smartkit_imported_energy").state) == pytest.approx(
            0.0008333, abs=1e-6
        )
        assert float(hass.states.get("sensor.smartkit_exported_energy").state) == pytest.approx(
            0.0008333, abs=1e-6
        )


async def test_smartkit_three_phase_details_and_energy(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="SmartKit",
        data={
            **CLOUD,
            "model": "smartkit",
            "three_phase": True,
            CONF_HOME_API_KEY: "home-key",
            CONF_GREEN_API_KEY: "green-key",
        },
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        side_effect=[
            Measurement(1000, 1000, 600, 100, 300),
            Measurement(750, 1000, 200, 350, 200),
            Measurement(900, 1030, 100, 500, 300),
            Measurement(700, 1030, 200, 200, 300),
        ],
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        powers = {
            "demand": (1000, 900),
            "production": (750, 700),
            "grid_import": (500, 300),
            "grid_export": (250, 100),
            "demand_f1": (600, 100),
            "demand_f2": (100, 500),
            "demand_f3": (300, 300),
            "production_f1": (200, 200),
            "production_f2": (350, 200),
            "production_f3": (200, 300),
            "grid_import_f1": (400, 0),
            "grid_import_f2": (0, 300),
            "grid_import_f3": (100, 0),
            "grid_export_f1": (0, 100),
            "grid_export_f2": (250, 0),
            "grid_export_f3": (0, 0),
        }
        for name, (initial, _) in powers.items():
            state = hass.states.get(f"sensor.smartkit_{name}")
            assert float(state.state) == initial
            assert state.attributes["unit_of_measurement"] == "W"
        await entry.runtime_data.async_refresh()
        for name, (_, updated) in powers.items():
            assert float(hass.states.get(f"sensor.smartkit_{name}").state) == updated

        energies = {
            "energy_consumed": 0.0079167,
            "energy_produced": 0.0060417,
            "imported_energy": 0.0033333,
            "exported_energy": 0.0014583,
            "energy_consumed_f1": 0.0029167,
            "energy_consumed_f2": 0.0025,
            "energy_consumed_f3": 0.0025,
            "energy_produced_f1": 0.0016667,
            "energy_produced_f2": 0.0022917,
            "energy_produced_f3": 0.0020833,
            "imported_energy_f1": 0.0016667,
            "imported_energy_f2": 0.00125,
            "imported_energy_f3": 0.0004167,
            "exported_energy_f1": 0.0004167,
            "exported_energy_f2": 0.0010417,
            "exported_energy_f3": 0,
        }
        for name, expected in energies.items():
            state = hass.states.get(f"sensor.smartkit_{name}")
            assert float(state.state) == pytest.approx(expected, abs=1e-6)
            assert state.attributes["unit_of_measurement"] == "kWh"
            assert state.attributes["device_class"] == "energy"
        assert {
            state.entity_id
            for state in hass.states.async_all()
            if state.entity_id.startswith("sensor.smartkit_")
        } == {f"sensor.smartkit_{name}" for name in powers.keys() | energies.keys()}
        assert get_measurement.await_count == 4

        get_measurement.side_effect = [
            Measurement(900, 1060, 100, None, 300),
            Measurement(700, 1060, 200, 200, 300),
        ]
        await entry.runtime_data.async_refresh()
        for name in powers:
            assert hass.states.get(f"sensor.smartkit_{name}").state == "unavailable"
        for name, expected in energies.items():
            assert float(hass.states.get(f"sensor.smartkit_{name}").state) == pytest.approx(
                expected, abs=1e-6
            )


async def test_smartkit_source_energy_uses_own_sample_timestamps(hass: HomeAssistant):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="SmartKit",
        data={
            **CLOUD,
            "model": "smartkit",
            CONF_HOME_API_KEY: "home-key",
            CONF_GREEN_API_KEY: "green-key",
        },
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        side_effect=[
            Measurement(600, 1000),
            Measurement(300, 1005),
            Measurement(600, 1030),
            Measurement(300, 1005),
            Measurement(600, 1030),
            Measurement(300, 1035),
        ],
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await entry.runtime_data.async_refresh()
        assert float(hass.states.get("sensor.smartkit_energy_consumed").state) == pytest.approx(
            0.005
        )
        assert float(hass.states.get("sensor.smartkit_energy_produced").state) == 0
        await entry.runtime_data.async_refresh()
        assert float(hass.states.get("sensor.smartkit_energy_consumed").state) == pytest.approx(
            0.005
        )
        assert float(hass.states.get("sensor.smartkit_energy_produced").state) == pytest.approx(
            0.0025
        )


async def test_smartkit_flow_requires_distinct_keys_and_validates_both(hass: HomeAssistant):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        user_input={
            "name": "SmartKit",
            "connection": "cloud",
            "model": "smartkit",
        },
    )
    assert result["step_id"] == "smartkit"
    assert {field.schema for field in result["data_schema"].schema} == {
        CONF_SMARTKIT_PHASES,
        CONF_HOME_API_KEY,
        CONF_GREEN_API_KEY,
    }

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_SMARTKIT_PHASES: SMARTKIT_PHASE_SINGLE,
            CONF_HOME_API_KEY: "same-key",
            CONF_GREEN_API_KEY: "same-key",
        },
    )
    assert result["errors"]["base"] == "same_smartkit_key"

    calls = []

    async def get_measurement(client):
        calls.append(client._api_key)
        return Measurement(600, 1000, 200, 200, 200)

    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new=get_measurement,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={
                CONF_HOME_API_KEY: "home-key",
                CONF_GREEN_API_KEY: "green-key",
                CONF_SMARTKIT_PHASES: SMARTKIT_PHASE_THREE,
            },
        )
    assert result["type"] == "create_entry"
    assert result["data"][CONF_HOME_API_KEY] == "home-key"
    assert result["data"][CONF_GREEN_API_KEY] == "green-key"
    assert result["data"]["three_phase"] is True
    assert "api_key" not in result["data"]
    assert calls[:2] == ["home-key", "green-key"]


async def test_smartkit_requires_cloud_connection(hass: HomeAssistant):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        user_input={
            "name": "SmartKit",
            "connection": "local",
            "model": "smartkit",
        },
    )
    assert result["type"] == "form"
    assert result["errors"]["base"] == "smartkit_cloud_required"


async def test_cloud_flow_duplicate_and_reconfigure(hass: HomeAssistant):
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] == "form"
        result = await submit_flow(hass, result, CLOUD)
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        entry = hass.config_entries.async_entries(DOMAIN)[0]
        assert entry.data["base_url"] == "https://api.powermeter.info"
        assert entry.runtime_data.client._url == "https://api.powermeter.info/getlastdata"
        entity_id = "sensor.meter_power"
        assert hass.states.get(entity_id).state == "10"

        duplicate = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        duplicate = await submit_flow(hass, duplicate, CLOUD)
        assert duplicate["reason"] == "already_configured"

        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
        result = await submit_flow(hass, result, {**CLOUD, "api_key": "new-key"})
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        assert entry.data["api_key"] == "new-key"
        assert len(hass.config_entries.async_entries(DOMAIN)) == 1
        assert hass.states.get(entity_id).state == "10"


async def test_cloud_flow_rejects_missing_key_and_empty_data(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={"name": "Meter", "connection": "cloud"}
    )
    assert result["step_id"] == "cloud"
    assert all(field.schema != "base_url" for field in result["data_schema"].schema)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input={})
    assert result["errors"]["api_key"] == "key_required"
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        side_effect=InvalidData("No current measurement is available"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={"api_key": CLOUD["api_key"]}
        )
    assert result["errors"]["base"] == "no_data"


async def test_model_selects_channels_for_existing_entry(hass: HomeAssistant, caplog):
    entry = MockConfigEntry(domain=DOMAIN, title="Meter", data=LOCAL)
    entry.add_to_hass(hass)
    sample = Measurement(135, 1000, 0, 135, 0)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=sample,
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get("sensor.meter_power").state == "135"
        assert hass.states.get("sensor.meter_power_f1") is None

        flow = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
        result = await submit_flow(hass, flow, {**LOCAL, "model": "green_vision"})
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        assert hass.states.get("sensor.meter_power").state == "135"
        assert hass.states.get("sensor.meter_power_f1").state == "0"
        assert hass.states.get("sensor.meter_power_f2").state == "135"
        assert hass.states.get("sensor.meter_power_f3").state == "0"

        get_measurement.return_value = Measurement(100, 1001, None, 100, 0)
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_power").state == "100"
        assert hass.states.get("sensor.meter_power_f1").state == "unavailable"
        assert hass.states.get("sensor.meter_power_f2").state == "100"
        assert "powera is missing or invalid" in caplog.text

        get_measurement.return_value = sample
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_power_f1").state == "0"

        get_measurement.side_effect = InvalidData("Measurement timestamp is stale or invalid")
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_power").state == "unavailable"
        assert hass.states.get("sensor.meter_power_f2").state == "unavailable"


@pytest.mark.parametrize(
    ("model", "has_phases"),
    [
        ("green_trifase", False),
        ("home_vision", True),
        ("one", False),
        ("tre_linee_separate_green", False),
        ("trifase_domestico_green", True),
    ],
)
async def test_model_preview_controls_channels(hass: HomeAssistant, model, has_phases):
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000, 1, 2, 3),
    ):
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await submit_flow(hass, flow, {**LOCAL, "model": model})
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        if model == "one":
            assert hass.states.get("sensor.meter_power") is None
            assert hass.states.get("sensor.meter_consumption").state == "1"
            assert hass.states.get("sensor.meter_production").state == "3"
            assert hass.states.get("sensor.meter_energy_consumed") is not None
            assert hass.states.get("sensor.meter_energy_produced") is not None
        else:
            assert hass.states.get("sensor.meter_power").state == "10"
        assert (hass.states.get("sensor.meter_power_f1") is not None) is has_phases


async def test_reconfigure_unspecified_preserves_old_phase_setting(hass: HomeAssistant):
    entry = MockConfigEntry(domain=DOMAIN, title="Meter", data={**LOCAL, "three_phase": True})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000, 1, 2, 3),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        flow = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
        result = await submit_flow(hass, flow, {**LOCAL, "model": "unspecified"})
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        assert entry.data["three_phase"] is True
        assert hass.states.get("sensor.meter_power_f1").state == "1"


@pytest.mark.parametrize(
    ("old_model", "new_model", "three_phase"),
    [
        ("home_edition_v1", "home_edition", False),
        ("green_edition_plus", "green_edition", False),
        ("professional_600", "professional", True),
        ("green_professional_xl", "green_professional", True),
    ],
)
async def test_grouped_model_reconfiguration(hass: HomeAssistant, old_model, new_model, three_phase):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Meter",
        data={**LOCAL, "model": old_model, "three_phase": three_phase},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000, 1, 2, 3),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        flow = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
        field = next(key for key in flow["data_schema"].schema if key.schema == "model")
        assert field.default() == new_model
        result = await submit_flow(hass, flow, {**LOCAL, "model": new_model})
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        assert entry.data["model"] == new_model
        assert entry.data["three_phase"] is three_phase
        assert (hass.states.get("sensor.meter_power_f1") is not None) is three_phase


@pytest.mark.parametrize("removed_model", ["home_bifase", "one_virtual_green"])
async def test_removed_models_are_not_selectable_but_can_be_reconfigured(
    hass: HomeAssistant, removed_model
):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Meter",
        data={**LOCAL, "model": removed_model, "three_phase": False},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        flow = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        )
        schema = flow["data_schema"]
        model_field = next(key for key in schema.schema if key.schema == "model")
        model_selector = schema.schema[model_field]
        assert removed_model not in model_selector.config["options"]
        assert model_field.default() == "unspecified"
        result = await submit_flow(hass, flow, {**LOCAL, "model": "unspecified"})
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        assert entry.data["three_phase"] is False
        assert hass.states.get("sensor.meter_power").state == "10"


async def test_local_battery_sensor_recovery(hass: HomeAssistant):
    entry = MockConfigEntry(domain=DOMAIN, title="Meter", data={**LOCAL, "has_battery": True})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000, battery=100),
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        battery = hass.states.get("sensor.meter_battery")
        assert battery.state == "100"
        assert battery.attributes["unit_of_measurement"] == "%"
        get_measurement.return_value = Measurement(10, 1000)
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_battery").state == "unavailable"
        assert hass.states.get("sensor.meter_power").state == "10"
        get_measurement.return_value = Measurement(10, 1000, battery=0)
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_battery").state == "0"


async def test_cloud_battery_sensor_recovery(hass: HomeAssistant, caplog):
    entry = MockConfigEntry(domain=DOMAIN, title="Meter", data={**CLOUD, "has_battery": True})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000, battery=75),
    ) as get_measurement:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        battery = hass.states.get("sensor.meter_battery")
        assert battery.state == "75"
        assert battery.attributes["unit_of_measurement"] == "%"
        get_measurement.return_value = Measurement(10, 1000)
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_battery").state == "unavailable"
        assert hass.states.get("sensor.meter_power").state == "10"
        assert "battery is missing or invalid" in caplog.text
        get_measurement.return_value = Measurement(10, 1000, battery=0)
        await entry.runtime_data.async_refresh()
        assert hass.states.get("sensor.meter_battery").state == "0"


async def test_existing_cloud_entry_uses_official_endpoint(hass: HomeAssistant):
    entry = MockConfigEntry(domain=DOMAIN, title="Meter", data=CLOUD)
    entry.add_to_hass(hass)
    with patch(
        "custom_components.powermeter.api.PowerMeterClient.async_get_measurement",
        new_callable=AsyncMock,
        return_value=Measurement(10, 1000),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert entry.runtime_data.client._url == "https://api.powermeter.info/getlastdata"
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await submit_flow(hass, flow, CLOUD)
        assert result["reason"] == "already_configured"


async def test_local_flow_requires_http_address(hass: HomeAssistant):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], user_input={"name": "Meter", "connection": "local"}
    )
    assert flow["step_id"] == "local"
    assert all(field.schema != "api_key" for field in flow["data_schema"].schema)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], user_input={"base_url": "https://example.com"}
    )
    assert result["errors"]["base"] == "invalid_input"
