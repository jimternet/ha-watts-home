"""Shared fixtures. The Watts client is mocked at the method level, so HA tests never touch the network."""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse

from custom_components.watts_home.api import WattsDevice, WattsLocation
from custom_components.watts_home.const import CONF_TOKEN, DOMAIN

FIXTURES = Path(__file__).parent / "fixtures"
USER_OID = "user-oid-1"


def load_fixture(name: str) -> Any:
    data = json.loads((FIXTURES / name).read_text())
    if isinstance(data, dict):
        data.pop("_comment", None)
    return data


def make_jwt(claims: dict[str, Any]) -> str:
    """Unsigned JWT-shaped token. The integration only reads claims, never verifies them."""
    enc = lambda obj: base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


def token_dict(oid: str = USER_OID, expires_in: float = 3600) -> dict[str, Any]:
    return {
        "access_token": make_jwt({"oid": oid, "scp": "manage"}),
        "refresh_token": "refresh-1",
        "expires_at": time.time() + expires_in,
        "id_token": make_jwt({"oid": oid}),
    }


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


class Http:
    """Thin wrapper over HA's AiohttpClientMocker that can return a sequence of responses per URL.

    Each response is a dict with optional status/json/text/exc/headers. The last one repeats.
    """

    def __init__(self) -> None:
        self.mock = AiohttpClientMocker()
        self.session = None

    def add(self, method: str, url, *responses: dict[str, Any]) -> None:
        remaining = list(responses) or [{}]

        async def side_effect(m, u, data):
            spec = remaining.pop(0) if len(remaining) > 1 else remaining[0]
            return AiohttpClientMockResponse(
                m, u, status=spec.get("status", 200), json=spec.get("json"), text=spec.get("text"), exc=spec.get("exc"),
                headers=spec.get("headers"),
            )

        self.mock.request(method, url, side_effect=side_effect)

    def calls(self, method: str | None = None, contains: str = "") -> list[tuple]:
        return [
            c for c in self.mock.mock_calls
            if (method is None or c[0].lower() == method.lower()) and contains in str(c[1])
        ]


@pytest.fixture
async def http():
    h = Http()
    h.session = h.mock.create_session(asyncio.get_running_loop())
    yield h
    await h.session.close()


@pytest.fixture
def us_units(hass: HomeAssistant) -> None:
    """Devices report °F. Use US units so states aren't converted to °C."""
    hass.config.units = US_CUSTOMARY_SYSTEM


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Watts Home", unique_id=USER_OID, data={CONF_TOKEN: token_dict()}
    )
    entry.add_to_hass(hass)
    return entry


@dataclass
class MockApi:
    """Mutable cloud state plus the patched client methods."""

    locations: list[dict[str, Any]] = field(default_factory=lambda: load_fixture("locations.json"))
    devices: list[dict[str, Any]] = field(
        default_factory=lambda: [
            load_fixture("sunstat_core_plus.json"),
            load_fixture("tekmar_563.json"),
            load_fixture("setpoint_170.json"),
            load_fixture("snowmelt_670.json"),
        ]
    )
    get_locations: AsyncMock = None
    get_location_devices: AsyncMock = None
    patch_device_settings: AsyncMock = None
    error: Exception | None = None

    def device(self, device_id: str) -> dict[str, Any]:
        return next(d for d in self.devices if d["deviceId"] == device_id)


@pytest.fixture
def mock_api():
    api = MockApi()

    async def _locations(self):
        if api.error:
            raise api.error
        return [WattsLocation(copy.deepcopy(loc)) for loc in api.locations]

    async def _devices(self, location_id):
        if api.error:
            raise api.error
        return [WattsDevice(copy.deepcopy(d)) for d in api.devices]

    async def _patch(self, device_id, settings):
        return None  # tests override side_effect/return_value when they need a reply

    base = "custom_components.watts_home.api.client.WattsHomeClient"
    with (
        patch(f"{base}.get_locations", autospec=True, side_effect=_locations) as loc,
        patch(f"{base}.get_location_devices", autospec=True, side_effect=_devices) as dev,
        patch(f"{base}.patch_device_settings", autospec=True, side_effect=_patch) as pat,
    ):
        api.get_locations, api.get_location_devices, api.patch_device_settings = loc, dev, pat
        yield api


@pytest.fixture
async def init_integration(hass: HomeAssistant, us_units, config_entry: MockConfigEntry, mock_api: MockApi):
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
