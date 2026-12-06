"""Tests for the PowerMeter API contract."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web
import aiohttp
import pytest

from custom_components.powermeter.api import (
    CannotConnect,
    CloudRequestGate,
    InvalidData,
    Measurement,
    PowerMeterClient,
    RateLimited,
    SmartKitClient,
    normalize_base_url,
    parse_measurement,
)
from custom_components.powermeter.const import CONNECTION_CLOUD, CONNECTION_LOCAL


@pytest.mark.parametrize("power", [0, "0", 510, "510.5"])
def test_valid_power(power):
    measurement = parse_measurement(
        {"power": power, "timestamp": "1000", "olddata": 0}, CONNECTION_CLOUD, 1000
    )
    assert measurement.power == float(power)


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"power": 0},
        {"power": "nan", "timestamp": 1000},
        {"power": 10**400, "timestamp": 1000},
        {"power": True, "timestamp": 1000},
        {"power": 0, "timestamp": 0},
        {"power": 0, "timestamp": 699},
        {"power": 0, "timestamp": 1031},
        {"power": 0, "timestamp": 1000, "olddata": "1"},
        {"power": 0, "timestamp": 1000, "olddata": "unknown"},
    ],
)
def test_invalid_or_stale_measurement(payload):
    with pytest.raises(InvalidData):
        parse_measurement(payload, CONNECTION_CLOUD, 1000)


def test_freshness_boundaries_and_local_has_no_olddata():
    assert parse_measurement({"power": 0, "timestamp": 700}, CONNECTION_LOCAL, 1000)
    assert parse_measurement({"power": 0, "timestamp": 1030}, CONNECTION_LOCAL, 1000)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("home_power", "green_power", "expected_import", "expected_export"),
    [(500, 200, 300, 0), (100, 300, 0, 200), (250, 250, 0, 0)],
)
async def test_smartkit_derives_non_negative_grid_flows(
    home_power, green_power, expected_import, expected_export
):
    home = Mock()
    home.async_get_measurement = AsyncMock(return_value=Measurement(home_power, 1000))
    green = Mock()
    green.async_get_measurement = AsyncMock(return_value=Measurement(green_power, 1000))

    measurement = await SmartKitClient(home, green, three_phase=False).async_get_measurement()

    assert measurement.power == home_power - green_power
    assert measurement.powera == expected_import
    assert measurement.powerc == expected_export
    assert measurement.timestamp == 1000
    assert measurement.home.power == home_power
    assert measurement.green.power == green_power


@pytest.mark.asyncio
async def test_smartkit_balances_each_phase_before_summing():
    home = Mock()
    home.async_get_measurement = AsyncMock(
        return_value=Measurement(200, 1000, 100, 0, 100)
    )
    green = Mock()
    green.async_get_measurement = AsyncMock(
        return_value=Measurement(200, 1000, 100, 100, 0)
    )

    measurement = await SmartKitClient(home, green, three_phase=True).async_get_measurement()

    assert measurement.power == 0
    assert measurement.powera == 100
    assert measurement.powerc == 100
    assert measurement.home == Measurement(200, 1000, 100, 0, 100)
    assert measurement.green == Measurement(200, 1000, 100, 100, 0)
    assert measurement.grid_import == Measurement(100, 1000, 0, 0, 100)
    assert measurement.grid_export == Measurement(100, 1000, 0, 100, 0)


@pytest.mark.asyncio
async def test_smartkit_rejects_missing_three_phase_data():
    home = Mock()
    home.async_get_measurement = AsyncMock(
        return_value=Measurement(200, 1000, 100, None, 100)
    )
    green = Mock()
    green.async_get_measurement = AsyncMock(
        return_value=Measurement(200, 1000, 100, 100, 0)
    )

    with pytest.raises(InvalidData, match="missing a phase measurement"):
        await SmartKitClient(home, green, three_phase=True).async_get_measurement()


def test_phase_values_preserve_zero_and_reject_invalid_individually():
    sample = parse_measurement(
        {"power": "135", "timestamp": 1000, "powera": 0, "powerb": "135", "powerc": None},
        CONNECTION_LOCAL,
        1000,
    )
    assert (sample.power, sample.powera, sample.powerb, sample.powerc) == (135, 0, 135, None)
    sample = parse_measurement(
        {"power": 12, "timestamp": 1000, "powera": "nan", "powerb": True},
        CONNECTION_CLOUD,
        1000,
    )
    assert (sample.power, sample.powera, sample.powerb, sample.powerc) == (12, None, None, None)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, 0), ("95", 95), (123, 100), (-1, None), ("bad", None), (None, None), (True, None)],
)
def test_local_battery_percentage(value, expected):
    sample = parse_measurement(
        {"power": 1, "timestamp": 1000, "vbatt": value}, CONNECTION_LOCAL, 1000
    )
    assert sample.battery == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, 0), ("95", 95), (100, 100), (101, None), (-1, None), ("bad", None), (None, None), (True, None)],
)
def test_cloud_battery_uses_charge_only(value, expected):
    sample = parse_measurement(
        {"power": 1, "timestamp": 1000, "vbatt": 42, "charge": value},
        CONNECTION_CLOUD,
        1000,
    )
    assert sample.battery == expected


@pytest.mark.parametrize(
    ("url", "connection"),
    [
        ("http://example.com", CONNECTION_CLOUD),
        ("https://example.com", CONNECTION_LOCAL),
        ("https://user:secret@example.com", CONNECTION_CLOUD),
        ("https://example.com/?apikey=secret", CONNECTION_CLOUD),
        ("https://example.com/#fragment", CONNECTION_CLOUD),
        ("http://host:99999", CONNECTION_LOCAL),
    ],
)
def test_reject_unsafe_urls(url, connection):
    with pytest.raises(ValueError):
        normalize_base_url(url, connection)


def test_url_keeps_proxy_prefix():
    assert normalize_base_url("https://example.com/proxy/", CONNECTION_CLOUD) == (
        "https://example.com/proxy"
    )


@pytest.mark.asyncio
async def test_local_request_and_invalid_json(socket_enabled):
    async def handler(request):
        if request.query.get("invalid"):
            return web.Response(text="not json")
        return web.json_response({"power": 0, "timestamp": 1000})

    app = web.Application()
    app.router.add_get("/getlastdata", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        async with aiohttp.ClientSession() as session:
            client = PowerMeterClient(
                session, f"http://127.0.0.1:{port}", CONNECTION_LOCAL, None, CloudRequestGate()
            )
            with patch("custom_components.powermeter.api.time.time", return_value=1000):
                assert (await client.async_get_measurement()).power == 0
            client._url += "?invalid=1"
            with pytest.raises(InvalidData):
                await client.async_get_measurement()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_cloud_request_rate_limit_and_secret_redaction():
    class Response:
        status = 429
        headers = {"Retry-After": "4"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    class Session:
        def get(self, url, **kwargs):
            assert url == "https://example.com/api/getlastdata"
            assert kwargs["params"] == {"apikey": "test-key"}
            assert kwargs["allow_redirects"] is False
            return Response()

    gate = CloudRequestGate()
    client = PowerMeterClient(Session(), "https://example.com/api", CONNECTION_CLOUD, "test-key", gate)
    with pytest.raises(RateLimited) as error:
        await client.async_get_measurement()
    assert error.value.retry_after == 4
    assert "test-key" not in str(error.value)
    assert gate.next_request > asyncio.get_running_loop().time() + 3


@pytest.mark.asyncio
async def test_connection_error_does_not_expose_url_or_key():
    class Session:
        def get(self, url, **kwargs):
            raise aiohttp.ClientError(f"{url}?apikey={kwargs['params']['apikey']}")

    client = PowerMeterClient(
        Session(), "https://example.com", CONNECTION_CLOUD, "test-key", CloudRequestGate()
    )
    with pytest.raises(CannotConnect) as error:
        await client.async_get_measurement()
    assert "test-key" not in str(error.value)
    assert "example.com" not in str(error.value)


@pytest.mark.asyncio
async def test_cloud_requests_are_serialized():
    gate = CloudRequestGate()
    gate.wait = AsyncMock()
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    second_started = asyncio.Event()
    first = PowerMeterClient(None, "https://example.com", CONNECTION_CLOUD, "first", gate)
    second = PowerMeterClient(None, "https://example.com", CONNECTION_CLOUD, "second", gate)

    async def first_request():
        first_started.set()
        await release_first.wait()
        return "first"

    async def second_request():
        second_started.set()
        return "second"

    first._request = first_request
    second._request = second_request
    first_task = asyncio.create_task(first.async_get_measurement())
    await first_started.wait()
    second_task = asyncio.create_task(second.async_get_measurement())
    await asyncio.sleep(0)
    assert not second_started.is_set()
    release_first.set()
    assert await asyncio.gather(first_task, second_task) == ["first", "second"]


@pytest.mark.asyncio
async def test_gate_honors_shared_delay():
    gate = CloudRequestGate()
    clock = Mock()
    clock.monotonic.return_value = 100
    with (
        patch("custom_components.powermeter.api.time", clock),
        patch("custom_components.powermeter.api.asyncio.sleep", new_callable=AsyncMock) as sleep,
    ):
        await gate.wait()
        assert gate.next_request == 102
        gate.defer(8)
        await gate.wait()
        sleep.assert_awaited_with(8)
