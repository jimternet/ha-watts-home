"""Async client for the Watts Home cloud API (https://home.watts.com/api).

Mirrors WattsHome.MAUI.Clients.* in the decompiled app: every request carries a B2C bearer
token and ``Api-Version: 2.0``. Responses use the envelope ``{errorNumber, errorMessage, body}``.
"""

from __future__ import annotations

import json as json_lib
import logging
from typing import Any

import aiohttp

from .auth import TokenManager
from .const import API_BASE_URL, API_VERSION, USER_AGENT
from .exceptions import (
    WattsHomeApiError,
    WattsHomeAuthError,
    WattsHomeConnectionError,
    WattsHomeRateLimitError,
)
from .models import WattsDevice, WattsLocation, ci_get
from .retry import parse_retry_after

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=30)


class WattsHomeClient:
    def __init__(self, session: aiohttp.ClientSession, token_manager: TokenManager) -> None:
        self._session = session
        self._tokens = token_manager

    # low level --------------------------------------------------------------
    async def request(
        self,
        method: str,
        *segments: str,
        params: dict[str, str] | None = None,
        json: Any = None,
        envelope: bool = True,
    ) -> Any:
        url = "/".join([API_BASE_URL, *[str(s) for s in segments]])
        for attempt in (1, 2):
            token = await self._tokens.async_get_access_token()
            headers = {
                "Authorization": f"Bearer {token}",
                "Api-Version": API_VERSION,
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            }
            try:
                async with self._session.request(
                    method, url, params=params, json=json, headers=headers, timeout=_TIMEOUT
                ) as resp:
                    text = await resp.text()
                    status = resp.status
                    retry_after = parse_retry_after(resp.headers.get("Retry-After"))
            except (aiohttp.ClientError, TimeoutError) as err:
                raise WattsHomeConnectionError(f"{method} {url} failed: {err}") from err

            if status == 401 and attempt == 1:
                # The token may have been revoked early. Refresh once and retry.
                await self._tokens.async_refresh()
                continue
            if status == 401:
                raise WattsHomeAuthError("The API rejected the access token.")
            if status == 429:
                raise WattsHomeRateLimitError(f"{method} {url} was rate limited (HTTP 429)", retry_after=retry_after)
            if status >= 400:
                err = WattsHomeApiError(f"{method} {url} returned HTTP {status}: {text[:300]}", status=status)
                err.retry_after = retry_after  # 503 may carry Retry-After too
                raise err
            break

        if not text:
            return None
        try:
            payload = json_lib.loads(text)
        except ValueError:
            return text
        if not envelope or not isinstance(payload, dict) or ci_get(payload, "body", "__missing__") == "__missing__":
            return payload
        error_number = ci_get(payload, "errorNumber") or 0
        if error_number:
            raise WattsHomeApiError(
                ci_get(payload, "errorMessage") or f"API error {error_number}", status=status, error_number=error_number
            )
        return ci_get(payload, "body")

    # read -------------------------------------------------------------------
    async def get_locations(self) -> list[WattsLocation]:
        body = await self.request("GET", "Location")
        return [WattsLocation(item) for item in _as_list(body)]

    async def get_location(self, location_id: str) -> WattsLocation:
        return WattsLocation(await self.request("GET", "Location", location_id))

    async def get_location_devices(self, location_id: str) -> list[WattsDevice]:
        body = await self.request("GET", "Location", location_id, "Devices")
        return [WattsDevice(item) for item in _as_list(body)]

    async def get_device(self, device_id: str) -> WattsDevice:
        return WattsDevice(await self.request("GET", "Device", device_id))

    async def refresh_device(self, device_id: str) -> WattsDevice:
        """Ask the cloud to poll the device for fresh state (GET /Device/{id}/Refresh)."""
        return WattsDevice(await self.request("GET", "Device", device_id, "Refresh"))

    async def get_user(self) -> Any:
        return await self.request("GET", "User", "Details")

    # write ------------------------------------------------------------------
    async def patch_device_settings(self, device_id: str, settings: dict[str, Any]) -> WattsDevice | None:
        """PATCH /Device/{id} with ``{"Settings": {...}}`` (DeviceDataRequest, PascalCase keys)."""
        _LOGGER.debug("PATCH Device/%s settings=%s", device_id, settings)
        body = await self.request("PATCH", "Device", device_id, json={"Settings": settings})
        return WattsDevice(body) if isinstance(body, dict) else None

    async def set_mode(self, device_id: str, mode: str) -> WattsDevice | None:
        """Set the mode. Valid values are in WattsDevice.mode_options (e.g. Off, Heat, Cool, Auto, Emer)."""
        return await self.patch_device_settings(device_id, {"Mode": mode})

    async def set_temperature(
        self,
        device: WattsDevice,
        heat: float | None = None,
        cool: float | None = None,
    ) -> WattsDevice | None:
        """Change setpoints the same way the app does (ThermostatDeviceService.SendDeviceTemperatureDataAsync).

        With the schedule on, a value different from the current target becomes a temporary
        hold (HeatHold / CoolHold). With the schedule off, it is written as the new setpoint (Heat / Cool).
        """
        result: WattsDevice | None = None
        for value, target, key in ((heat, device.heat_setpoint, "Heat"), (cool, device.cool_setpoint, "Cool")):
            if value is None:
                continue
            if not device.schedule_enabled:
                result = await self.patch_device_settings(device.id, {key: value}) or result
            elif target is None or abs(target - value) > 0.01:
                result = await self.patch_device_settings(device.id, {f"{key}Hold": value}) or result
        return result

    async def cancel_hold(self, device: WattsDevice) -> WattsDevice | None:
        """Return to the schedule (ThermostatDeviceService.CancelHold sends null holds)."""
        settings: dict[str, Any] = {}
        mode = (device.mode or "").lower()
        if mode in ("heat", "emer", "auto"):
            settings["HeatHold"] = None
        if mode in ("cool", "auto"):
            settings["CoolHold"] = None
        if not settings:
            return None
        return await self.patch_device_settings(device.id, settings)

    async def set_schedule_enabled(self, device_id: str, enabled: bool) -> WattsDevice | None:
        return await self.patch_device_settings(device_id, {"SchedEnable": "On" if enabled else "Off"})

    async def set_fan_mode(self, device_id: str, fan: str) -> WattsDevice | None:
        return await self.patch_device_settings(device_id, {"Fan": fan})

    async def set_setting(self, device_id: str, key: str, value: str | float) -> WattsDevice | None:
        """Write one {"Val": ...} setting. Whole numbers go out as ints, the way the API reports them."""
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return await self.patch_device_settings(device_id, {key: value})

    async def set_location_away(self, location_id: str, away: bool) -> WattsLocation | None:
        """PATCH /Location/{id}/State with UpdateAwayStateRequest {awayState: 0 Home | 1 Away}."""
        body = await self.request("PATCH", "Location", location_id, "State", json={"awayState": 1 if away else 0})
        return WattsLocation(body) if isinstance(body, dict) else None


def _as_list(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, list):
        return [b for b in body if isinstance(b, dict)]
    if isinstance(body, dict):
        items = ci_get(body, "items")
        if isinstance(items, list):
            return [b for b in items if isinstance(b, dict)]
    return []
