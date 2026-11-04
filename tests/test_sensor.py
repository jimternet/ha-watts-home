"""Layer 2: temperature and humidity sensors (TESTING.md S1–S2)."""

from __future__ import annotations

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT, PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant


async def test_s1_sensors_created(hass: HomeAssistant, init_integration):
    expected = {
        "sensor.bathroom_floor_room_temperature": "70.0",
        "sensor.bathroom_floor_floor_temperature": "70.0",
        "sensor.living_room_room_temperature": "66.5",
        "sensor.living_room_outdoor_temperature": "31.0",
        "sensor.living_room_humidity": "38.0",
        "sensor.boiler_setpoint_water_temperature": "138.0",
        "sensor.driveway_slab_temperature": "34.0",
        "sensor.driveway_outdoor_temperature": "28.0",
    }
    for entity_id, value in expected.items():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.state == value, entity_id
    temp = hass.states.get("sensor.bathroom_floor_floor_temperature").attributes
    assert temp[ATTR_UNIT_OF_MEASUREMENT] == UnitOfTemperature.FAHRENHEIT and temp[ATTR_DEVICE_CLASS] == "temperature"
    hum = hass.states.get("sensor.living_room_humidity").attributes
    assert hum[ATTR_UNIT_OF_MEASUREMENT] == PERCENTAGE


async def test_s2_absent_and_faulted_probes_skipped(hass: HomeAssistant, init_integration):
    assert hass.states.get("sensor.living_room_floor_temperature") is None  # Absent
    assert hass.states.get("sensor.living_room_slab_temperature") is None  # Short
    assert hass.states.get("sensor.bathroom_floor_humidity") is None
    assert len(hass.states.async_entity_ids("sensor")) == 8
