"""Layer 2: setup, unload, polling, token persistence (TESTING.md I1–I6)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.watts_home.api import TokenSet, WattsHomeApiError, WattsHomeAuthError, WattsHomeConnectionError
from custom_components.watts_home.const import CONF_TOKEN, DOMAIN, UPDATE_INTERVAL

from .conftest import token_dict


async def test_i1_setup_and_unload(hass: HomeAssistant, init_integration):
    entry = init_integration
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("climate.bathroom_floor") is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_i2_auth_failure_starts_reauth(hass: HomeAssistant, us_units, config_entry, mock_api):
    mock_api.error = WattsHomeAuthError("expired")
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]


@pytest.mark.parametrize("error", [WattsHomeConnectionError("down"), WattsHomeApiError("500", status=500)])
async def test_i3_cloud_failure_retries(hass: HomeAssistant, us_units, config_entry, mock_api, error):
    mock_api.error = error
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_i4_refreshed_tokens_are_persisted(hass: HomeAssistant, init_integration):
    entry = init_integration
    new = TokenSet.from_dict(token_dict())
    new.refresh_token = "refresh-ROTATED"
    with patch("custom_components.watts_home.api.auth._token_request", AsyncMock(return_value=new)):
        await entry.runtime_data.client._tokens.async_refresh()
    assert entry.data[CONF_TOKEN]["refresh_token"] == "refresh-ROTATED"


async def test_i5_poll_failure_then_recovery(hass: HomeAssistant, init_integration, mock_api, freezer: FrozenDateTimeFactory):
    mock_api.error = WattsHomeConnectionError("down")
    freezer.tick(UPDATE_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("climate.bathroom_floor").state == STATE_UNAVAILABLE

    mock_api.error = None
    freezer.tick(UPDATE_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("climate.bathroom_floor").state == "heat"


async def test_i5_poll_picks_up_cloud_changes(hass: HomeAssistant, init_integration, mock_api, freezer):
    mock_api.device("dev-sunstat")["data"]["Target"]["Heat"] = 74
    freezer.tick(UPDATE_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("climate.bathroom_floor").attributes["temperature"] == 74


async def test_i6_device_registry(hass: HomeAssistant, init_integration, device_registry: dr.DeviceRegistry):
    devices = {
        next(iter(d.identifiers))[1]: d
        for d in dr.async_entries_for_config_entry(device_registry, init_integration.entry_id)
    }
    assert set(devices) == {"dev-sunstat", "dev-tekmar", "dev-170", "dev-snow"}
    assert all(next(iter(d.identifiers))[0] == DOMAIN for d in devices.values())
    sunstat = devices["dev-sunstat"]
    assert sunstat.manufacturer == "Watts" and sunstat.model == "SunStat Core Plus"
    assert sunstat.name == "Bathroom Floor"
    assert devices["dev-snow"].model == "tekmar Snowmelt 670"
