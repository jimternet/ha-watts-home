"""Layer 2: setup, unload, polling, token persistence (TESTING.md I1–I6)."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.watts_home.api import (
    TokenSet,
    WattsHomeApiError,
    WattsHomeAuthError,
    WattsHomeConnectionError,
    WattsHomeRateLimitError,
)
from custom_components.watts_home.api.const import VERSION
from custom_components.watts_home.const import CONF_SCAN_INTERVAL, CONF_TOKEN, DOMAIN

from .conftest import token_dict

UPDATE_INTERVAL = timedelta(seconds=120)  # default poll interval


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
    freezer.tick(init_integration.runtime_data.update_interval)  # backed off after the failure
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


# Polling load and backoff (TESTING.md P1–P7) ----------------------------------------------
async def _tick(hass, freezer, delta: timedelta) -> None:
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _polls(mock_api) -> int:
    return mock_api.get_locations.await_count


async def test_p1_default_interval_matches_app(hass: HomeAssistant, freezer, init_integration, mock_api):
    coordinator = init_integration.runtime_data
    assert coordinator.update_interval == timedelta(seconds=120)
    start = _polls(mock_api)
    await _tick(hass, freezer, timedelta(seconds=60))
    assert _polls(mock_api) == start  # nothing at 60 s
    await _tick(hass, freezer, timedelta(seconds=60))
    assert _polls(mock_api) == start + 1
    # One locations call plus one devices call per location, per poll.
    assert mock_api.get_location_devices.await_count == 2


async def test_p2_interval_from_options(hass: HomeAssistant, us_units, config_entry, mock_api):
    hass.config_entries.async_update_entry(config_entry, options={CONF_SCAN_INTERVAL: 300})
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.runtime_data.update_interval == timedelta(seconds=300)


async def test_p3_changing_options_applies_without_reload(hass: HomeAssistant, init_integration):
    coordinator = init_integration.runtime_data
    hass.config_entries.async_update_entry(init_integration, options={CONF_SCAN_INTERVAL: 600})
    await hass.async_block_till_done()
    assert init_integration.runtime_data is coordinator  # no reload, no extra sign-in traffic
    assert coordinator.base_interval == coordinator.update_interval == timedelta(seconds=600)


async def test_p4_failures_back_off_exponentially_then_reset(hass, init_integration, mock_api, freezer):
    coordinator = init_integration.runtime_data
    mock_api.error = WattsHomeConnectionError("down")
    seen = []
    for _ in range(5):
        await _tick(hass, freezer, coordinator.update_interval)
        seen.append(int(coordinator.update_interval.total_seconds()))
    assert seen == [240, 480, 900, 900, 900]  # doubles, capped at 15 min

    mock_api.error = None
    await _tick(hass, freezer, coordinator.update_interval)
    assert coordinator.update_interval == timedelta(seconds=120) and coordinator.failures == 0
    assert hass.states.get("climate.bathroom_floor").state == "heat"


async def test_p4_backoff_means_fewer_calls(hass, freezer, init_integration, mock_api):
    mock_api.error = WattsHomeApiError("HTTP 500", status=500)
    start = _polls(mock_api)
    for _ in range(60):  # one simulated hour, a minute at a time
        await _tick(hass, freezer, timedelta(minutes=1))
    # 120 s, 240, 480, 900, 900, 900 ... => far fewer than the 30 polls a steady 120 s would make
    assert _polls(mock_api) - start <= 7


async def test_p5_retry_after_is_honoured_and_capped(hass, init_integration, mock_api, freezer):
    coordinator = init_integration.runtime_data
    mock_api.error = WattsHomeRateLimitError("429", retry_after=1800)
    await _tick(hass, freezer, coordinator.update_interval)
    assert coordinator.update_interval == timedelta(seconds=1800)  # longer than the 240 s backoff

    mock_api.error = WattsHomeRateLimitError("429", retry_after=86400)
    await _tick(hass, freezer, coordinator.update_interval)
    assert coordinator.update_interval == timedelta(hours=1)


async def test_p6_auth_failure_stops_polling(hass, init_integration, mock_api, freezer):
    mock_api.error = WattsHomeAuthError("revoked")
    await _tick(hass, freezer, UPDATE_INTERVAL)
    after_failure = _polls(mock_api)
    for _ in range(10):
        await _tick(hass, freezer, timedelta(minutes=15))
    assert _polls(mock_api) == after_failure
    assert [f["context"]["source"] for f in hass.config_entries.flow.async_progress()] == ["reauth"]


async def _command(hass) -> None:
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": "climate.bathroom_floor", "temperature": 72}, blocking=True
    )
    await hass.async_block_till_done()


async def test_p8_polls_faster_for_a_while_after_a_command(hass, freezer, init_integration, mock_api):
    coordinator = init_integration.runtime_data
    await _command(hass)
    start = _polls(mock_api)
    await _tick(hass, freezer, timedelta(seconds=31))
    assert _polls(mock_api) == start + 1
    for _ in range(10):
        await _tick(hass, freezer, timedelta(seconds=31))
    assert coordinator.update_interval == timedelta(seconds=120)
    start = _polls(mock_api)
    await _tick(hass, freezer, timedelta(seconds=60))
    assert _polls(mock_api) == start  # back to normal


async def test_p9_faster_polling_never_shortens_a_backoff(hass, freezer, init_integration, mock_api):
    coordinator = init_integration.runtime_data
    mock_api.error = WattsHomeRateLimitError("429", retry_after=1800)
    await _tick(hass, freezer, coordinator.update_interval)
    coordinator.poll_faster()
    assert coordinator.update_interval == timedelta(seconds=1800)


def test_p7_version_matches_manifest():
    manifest = Path(__file__).parents[1] / "custom_components" / "watts_home" / "manifest.json"
    assert json.loads(manifest.read_text())["version"] == VERSION


# Devices that are offline when Home Assistant starts (TESTING.md I7) -------------------------
async def test_i7_device_offline_at_startup_gets_entities_when_it_returns(
    hass: HomeAssistant, us_units, config_entry, mock_api, freezer
):
    # What the cloud sends for a disconnected thermostat: no data block at all.
    online_data = mock_api.device("dev-sunstat")["data"]
    mock_api.device("dev-sunstat").update(data=None, isConnected=False)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("climate.bathroom_floor") is None

    mock_api.device("dev-sunstat").update(data=online_data, isConnected=True)
    await _tick(hass, freezer, UPDATE_INTERVAL)
    assert hass.states.get("climate.bathroom_floor").state == "heat"
    assert hass.states.get("sensor.bathroom_floor_room_temperature").state == "70.0"
    assert hass.states.get("sensor.bathroom_floor_floor_temperature").state == "70.0"

    # Later polls must not add the same entities twice.
    await _tick(hass, freezer, UPDATE_INTERVAL)
    assert len(hass.states.async_entity_ids("climate")) == 3
    assert len(hass.states.async_entity_ids("sensor")) == 9
