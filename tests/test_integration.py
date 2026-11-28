"""Test configuration, reconfiguration, and the Home Assistant sensor."""

from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations
from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest

from custom_components.powermeter.api import InvalidData, Measurement
from custom_components.powermeter.const import DOMAIN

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
    assert result["step_id"] == data["connection"]
    details = (
        {"api_key": data["api_key"]}
        if data["connection"] == "cloud"
        else {"base_url": data["base_url"]}
    )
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
        "Home", "Green", "Home Trifase", "Green Trifase", "Professional XL",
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
