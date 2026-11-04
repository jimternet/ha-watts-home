"""Layer 2: thermostat entity (TESTING.md CL1–CL12)."""

from __future__ import annotations

import pytest
from homeassistant.components.climate import (
    ATTR_FAN_MODE,
    ATTR_HVAC_ACTION,
    ATTR_HVAC_MODE,
    ATTR_HVAC_MODES,
    ATTR_PRESET_MODE,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    SERVICE_SET_FAN_MODE,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_PRESET_MODE,
    SERVICE_SET_TEMPERATURE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    HVACAction,
    HVACMode,
)
from homeassistant.components.climate import (
    DOMAIN as CLIMATE,
)
from homeassistant.const import ATTR_ENTITY_ID, ATTR_TEMPERATURE, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.watts_home.api import WattsDevice, WattsHomeApiError

SUNSTAT = "climate.bathroom_floor"
TEKMAR = "climate.living_room"
SETPOINT = "climate.boiler_setpoint"


async def _call(hass, service, entity_id, **data):
    await hass.services.async_call(CLIMATE, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True)


def _patched(mock_api):
    """Settings dicts sent, in order, as (device_id, settings)."""
    return [(c.args[1], c.args[2]) for c in mock_api.patch_device_settings.await_args_list]


async def test_cl1_sunstat_state(hass: HomeAssistant, init_integration):
    state = hass.states.get(SUNSTAT)
    assert state.state == HVACMode.HEAT
    a = state.attributes
    assert a[ATTR_HVAC_MODES] == [HVACMode.OFF, HVACMode.HEAT]
    assert a[ATTR_HVAC_ACTION] == HVACAction.IDLE  # Op "Off" while in Heat mode
    assert a[ATTR_TEMPERATURE] == 70 and a["current_temperature"] == 70
    assert a["min_temp"] == 40 and a["max_temp"] == 85 and a["target_temp_step"] == 1
    assert ATTR_PRESET_MODE not in a and "fan_modes" not in a
    assert a["control_sensor"] == "Floor" and a["schedule_enabled"] is False


async def test_cl2_tekmar_state(hass: HomeAssistant, init_integration):
    a = hass.states.get(TEKMAR).attributes
    assert a[ATTR_HVAC_MODES] == [HVACMode.OFF, HVACMode.HEAT, HVACMode.COOL, HVACMode.HEAT_COOL]
    assert a[ATTR_HVAC_ACTION] == HVACAction.HEATING
    assert a["preset_modes"] == ["none", "emergency_heat"] and a[ATTR_PRESET_MODE] == "none"
    assert a["fan_modes"] == ["Auto", "On"] and a[ATTR_FAN_MODE] == "Auto"
    # HA shows °F thermostats in whole degrees (like the Watts app); the room sensor keeps 66.5.
    assert a["current_temperature"] == 66 and a["current_humidity"] == 38
    assert a["min_temp"] == 45 and a["max_temp"] == 90


async def test_cl3_set_temperature_schedule_off_writes_setpoint(hass, init_integration, mock_api):
    await _call(hass, SERVICE_SET_TEMPERATURE, SUNSTAT, **{ATTR_TEMPERATURE: 72})
    assert _patched(mock_api) == [("dev-sunstat", {"Heat": 72})]


async def test_cl3_set_temperature_schedule_on_holds(hass, init_integration, mock_api):
    await _call(hass, SERVICE_SET_TEMPERATURE, TEKMAR, **{ATTR_TEMPERATURE: 70})
    assert _patched(mock_api) == [("dev-tekmar", {"HeatHold": 70})]


async def test_cl4_heat_cool_range(hass, us_units, config_entry, mock_api):
    mock_api.device("dev-tekmar")["data"]["Mode"]["Val"] = "Auto"
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    a = hass.states.get(TEKMAR).attributes
    assert a[ATTR_TARGET_TEMP_LOW] == 68 and a[ATTR_TARGET_TEMP_HIGH] == 76
    await _call(hass, SERVICE_SET_TEMPERATURE, TEKMAR, **{ATTR_TARGET_TEMP_LOW: 67, ATTR_TARGET_TEMP_HIGH: 77})
    assert _patched(mock_api) == [("dev-tekmar", {"HeatHold": 67}), ("dev-tekmar", {"CoolHold": 77})]


@pytest.mark.parametrize(("hvac", "watts"), [(HVACMode.OFF, "Off"), (HVACMode.HEAT, "Heat")])
async def test_cl5_set_hvac_mode(hass, init_integration, mock_api, hvac, watts):
    await _call(hass, SERVICE_SET_HVAC_MODE, SUNSTAT, **{ATTR_HVAC_MODE: hvac})
    assert _patched(mock_api) == [("dev-sunstat", {"Mode": watts})]


async def test_cl5_heat_cool_maps_to_auto(hass, init_integration, mock_api):
    await _call(hass, SERVICE_SET_HVAC_MODE, TEKMAR, **{ATTR_HVAC_MODE: HVACMode.HEAT_COOL})
    assert _patched(mock_api) == [("dev-tekmar", {"Mode": "Auto"})]


async def test_cl6_unsupported_mode_rejected(hass, init_integration, mock_api):
    with pytest.raises(HomeAssistantError):
        await _call(hass, SERVICE_SET_HVAC_MODE, SUNSTAT, **{ATTR_HVAC_MODE: HVACMode.COOL})
    mock_api.patch_device_settings.assert_not_awaited()


async def test_cl7_turn_on_off(hass, us_units, config_entry, mock_api):
    mock_api.device("dev-sunstat")["data"]["Mode"]["Val"] = "Off"
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SUNSTAT).state == HVACMode.OFF
    await _call(hass, SERVICE_TURN_ON, SUNSTAT)
    await _call(hass, SERVICE_TURN_OFF, SUNSTAT)
    await _call(hass, SERVICE_TURN_ON, TEKMAR)  # prefers Auto when offered
    assert _patched(mock_api) == [
        ("dev-sunstat", {"Mode": "Heat"}),
        ("dev-sunstat", {"Mode": "Off"}),
        ("dev-tekmar", {"Mode": "Auto"}),
    ]


async def test_cl8_emergency_heat_preset(hass, init_integration, mock_api):
    await _call(hass, SERVICE_SET_PRESET_MODE, TEKMAR, **{ATTR_PRESET_MODE: "emergency_heat"})
    await _call(hass, SERVICE_SET_PRESET_MODE, TEKMAR, **{ATTR_PRESET_MODE: "none"})
    assert _patched(mock_api) == [("dev-tekmar", {"Mode": "Emer"}), ("dev-tekmar", {"Mode": "Heat"})]


async def test_fan_mode(hass, init_integration, mock_api):
    await _call(hass, SERVICE_SET_FAN_MODE, TEKMAR, **{ATTR_FAN_MODE: "On"})
    assert _patched(mock_api) == [("dev-tekmar", {"Fan": "On"})]


async def test_cl9_api_error_surfaces(hass, init_integration, mock_api):
    mock_api.patch_device_settings.side_effect = WattsHomeApiError("HTTP 422", status=422)
    with pytest.raises(HomeAssistantError, match="Watts Home command failed"):
        await _call(hass, SERVICE_SET_TEMPERATURE, SUNSTAT, **{ATTR_TEMPERATURE: 72})


async def test_cl10_patch_reply_applied_immediately(hass, init_integration, mock_api):
    """The PATCH reply updates the state; the follow-up poll then confirms it."""
    async def reply(_self, device_id, settings):
        mock_api.device(device_id)["data"]["Target"]["Heat"] = settings["Heat"]  # the cloud now has it
        return WattsDevice({"deviceId": device_id, "data": {**mock_api.device(device_id)["data"]}})

    mock_api.patch_device_settings.side_effect = reply
    await _call(hass, SERVICE_SET_TEMPERATURE, SUNSTAT, **{ATTR_TEMPERATURE: 73})
    await hass.async_block_till_done()
    a = hass.states.get(SUNSTAT).attributes
    assert a[ATTR_TEMPERATURE] == 73
    assert a["model"] == "SunStat Core Plus"  # merge kept fields the PATCH reply omitted


async def test_cl11_offline_unavailable(hass, us_units, config_entry, mock_api):
    mock_api.device("dev-sunstat")["isConnected"] = False
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SUNSTAT).state == STATE_UNAVAILABLE


async def test_cl12_snowmelt_has_no_climate(hass, init_integration):
    assert hass.states.get("climate.driveway") is None
    assert hass.states.get(SETPOINT).attributes["max_temp"] == 180
    assert len(hass.states.async_entity_ids(CLIMATE)) == 3
