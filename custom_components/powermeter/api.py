"""Read current PowerMeter measurements without exposing credentials."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
import time
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from .const import CONNECTION_CLOUD, CONNECTION_LOCAL, MAX_FUTURE_SKEW, MAX_SAMPLE_AGE


class PowerMeterError(Exception):
    """A safe-to-display PowerMeter error."""


class InvalidData(PowerMeterError):
    """The service did not provide a usable current measurement."""


class CannotConnect(PowerMeterError):
    """The service could not be contacted."""


class RateLimited(PowerMeterError):
    """The service requested a delay before another request."""

    def __init__(self, retry_after: float) -> None:
        super().__init__("The cloud service is rate limiting requests")
        self.retry_after = retry_after


@dataclass(frozen=True)
class Measurement:
    """A valid instantaneous power measurement."""

    power: float
    timestamp: float
    powera: float | None = None
    powerb: float | None = None
    powerc: float | None = None
    battery: float | None = None


def normalize_base_url(value: str, connection: str) -> str:
    """Validate the configured endpoint, retaining any reverse-proxy prefix."""
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError as err:
        raise ValueError("Invalid URL") from err
    schemes = {CONNECTION_CLOUD: "https", CONNECTION_LOCAL: "http"}
    if (
        connection not in schemes
        or parts.scheme.lower() != schemes[connection]
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or any(c.isspace() for c in value)
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError("Invalid URL")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise InvalidData("Measurement contains an invalid number")
    try:
        result = float(value)
    except (ValueError, OverflowError) as err:
        raise InvalidData("Measurement contains an invalid number") from err
    if not math.isfinite(result):
        raise InvalidData("Measurement contains an invalid number")
    return result


def _optional_number(value: object) -> float | None:
    try:
        return _number(value)
    except InvalidData:
        return None


def parse_measurement(payload: object, connection: str, now: float) -> Measurement:
    """Validate the sample, preserving a genuine zero power reading."""
    if not isinstance(payload, dict) or "power" not in payload or "timestamp" not in payload:
        raise InvalidData("No current measurement is available")
    if connection == CONNECTION_CLOUD:
        olddata = payload.get("olddata")
        if olddata is not None:
            if olddata not in (0, 1, "0", "1", False, True):
                raise InvalidData("Invalid old-data flag")
            if olddata in (1, "1", True):
                raise InvalidData("The cloud reports an old measurement")
    power = _number(payload["power"])
    timestamp = _number(payload["timestamp"])
    if timestamp <= 0 or now - timestamp > MAX_SAMPLE_AGE or timestamp - now > MAX_FUTURE_SKEW:
        raise InvalidData("Measurement timestamp is stale or invalid")
    battery_field = "charge" if connection == CONNECTION_CLOUD else "vbatt"
    battery = _optional_number(payload.get(battery_field))
    if battery is not None:
        if battery < 0 or (connection == CONNECTION_CLOUD and battery > 100):
            battery = None
        elif connection == CONNECTION_LOCAL:
            battery = min(battery, 100.0)
    return Measurement(
        power=power,
        timestamp=timestamp,
        powera=_optional_number(payload.get("powera")),
        powerb=_optional_number(payload.get("powerb")),
        powerc=_optional_number(payload.get("powerc")),
        battery=battery,
    )


def _retry_after(value: str | None) -> float:
    if value:
        try:
            seconds = float(value)
            if math.isfinite(seconds):
                return max(1.0, seconds)
        except ValueError:
            try:
                date = parsedate_to_datetime(value)
                if date.tzinfo is None:
                    date = date.replace(tzinfo=timezone.utc)
                return max(1.0, (date - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    return 30.0


class CloudRequestGate:
    """Serialize cloud requests and enforce a shared conservative delay."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.next_request = 0.0

    async def wait(self) -> None:
        await asyncio.sleep(max(0.0, self.next_request - time.monotonic()))
        self.next_request = time.monotonic() + 2.0

    def defer(self, seconds: float) -> None:
        self.next_request = max(self.next_request, time.monotonic() + seconds)


class PowerMeterClient:
    """Read either the cloud asset endpoint or the local device endpoint."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        connection: str,
        api_key: str | None,
        gate: CloudRequestGate,
    ) -> None:
        self._session = session
        self._url = f"{normalize_base_url(base_url, connection)}/getlastdata"
        self._connection = connection
        self._api_key = api_key
        self._gate = gate

    async def async_get_measurement(self) -> Measurement:
        if self._connection == CONNECTION_CLOUD:
            async with self._gate.lock:
                await self._gate.wait()
                return await self._request()
        return await self._request()

    async def _request(self) -> Measurement:
        params = {"apikey": self._api_key} if self._connection == CONNECTION_CLOUD else None
        try:
            async with self._session.get(
                self._url,
                params=params,
                headers={"Accept": "application/json"},
                timeout=aiohttp.ClientTimeout(total=10),
                allow_redirects=False,
            ) as response:
                if response.status == 429:
                    retry = _retry_after(response.headers.get("Retry-After"))
                    if self._connection == CONNECTION_CLOUD:
                        self._gate.defer(retry)
                    raise RateLimited(retry)
                if response.status != 200:
                    raise CannotConnect(f"Service returned HTTP {response.status}")
                try:
                    payload = await response.json(content_type=None)
                except (ValueError, UnicodeDecodeError, aiohttp.ContentTypeError):
                    raise InvalidData("Service returned invalid JSON") from None
        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise CannotConnect("Unable to contact the PowerMeter service") from None
        return parse_measurement(payload, self._connection, time.time())
