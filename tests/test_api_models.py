"""Layer 1: JSON → model views across device families (TESTING.md M1–M9)."""

from __future__ import annotations

import pytest

from custom_components.watts_home.api import WattsDevice, WattsLocation

from .conftest import load_fixture


def test_m1_real_sunstat_core_plus():
    d = WattsDevice(load_fixture("sunstat_core_plus.json"))
    assert d.id == "dev-sunstat" and d.location_id == "loc-1"
    assert d.model_name == "SunStat Core Plus" and d.is_thermostat and not d.is_snowmelt
    assert not d.is_offline and d.is_connected is True
    assert d.mode == "Heat" and d.mode_options == ["Off", "Heat"]
    assert d.heat_setpoint == 70 and d.cool_setpoint is None
    assert d.heat_range == (40.0, 85.0) and d.temp_step == 1.0  # Target.Min/Max, not Schedule (99)
    assert d.current_temperature == 70 and d.available_sensors == ["Room", "Floor"]
    assert d.target_sensor == "Floor" and d.operating_state == "Off"
    assert not d.schedule_enabled and not d.hold_active
    assert d.temp_unit == "F" and d.usage_unit == "kWh" and "Heat" in d.energy
    assert d.fan_options == [] and d.humidity is None


def test_m2_tekmar_563():
    d = WattsDevice(load_fixture("tekmar_563.json"))
    assert d.model_name == "tekmar Thermostat 563"
    assert d.heat_range == (45.0, 90.0) and d.cool_range == (50.0, 95.0)
    assert d.usage_unit == "h"
    assert d.schedule_enabled and d.fan_mode == "Auto" and d.fan_options == ["Auto", "On"]
    assert d.humidity == 38.0


def test_m3_setpoint_control_170():
    d = WattsDevice(load_fixture("setpoint_170.json"))
    assert d.heat_range == (50.0, 180.0)
    assert d.sensor_value("Water") == 138.0


def test_m4_snowmelt_is_not_thermostat():
    d = WattsDevice(load_fixture("snowmelt_670.json"))
    assert d.is_snowmelt and not d.is_thermostat
    assert d.available_sensors == ["Outdoor", "Slab"]


@pytest.mark.parametrize(
    "raw",
    [
        {"deviceId": "x", "isConnected": False, "data": {"Schedule": {}}},
        {"deviceId": "x", "isConnected": True, "data": {"Schedule": None}},
        {"deviceId": "x", "data": {}},
    ],
)
def test_m5_offline(raw):
    assert WattsDevice(raw).is_offline


def test_m6_faulted_sensors_excluded():
    d = WattsDevice(load_fixture("tekmar_563.json"))
    assert d.sensor_value("Floor") is None  # Absent
    assert d.sensor_value("Slab") is None  # Short
    assert d.available_sensors == ["Room", "Outdoor"]


def test_m7_case_insensitive():
    d = WattsDevice({"DeviceID": "x", "DATA": {"mode": {"val": "Cool", "ENUM": ["Cool"]}, "schedule": {}}})
    assert d.id == "x" and d.mode == "Cool" and d.mode_options == ["Cool"] and not d.is_offline


def test_m8_current_temperature_fallbacks():
    def dev(sensor, sensors):
        return WattsDevice({"deviceId": "x", "data": {"Target": {"Sensor": sensor}, "Sensors": sensors}})

    okay = lambda v: {"Val": v, "Status": "Okay"}  # noqa: E731
    assert dev("Floor", {"Room": okay(68), "Floor": okay(75)}).current_temperature == 75
    assert dev("Floor", {"Room": okay(68), "Floor": {"Status": "Open"}}).current_temperature == 68
    assert dev(None, {"Floor": okay(71)}).current_temperature == 71
    assert dev(None, {}).current_temperature is None


@pytest.mark.parametrize(("state", "away"), [(0, False), (1, True), ("Away", True), ("Home", False), (None, False)])
def test_m9_location_away(state, away):
    loc = WattsLocation({"locationId": "l", "awayState": state, "supportsAway": True})
    assert loc.is_away is away and loc.supports_away


def test_unknown_model_falls_back_to_device_type():
    assert WattsDevice({"deviceId": "x", "modelId": 99, "deviceType": "Gizmo"}).model_name == "Gizmo"
