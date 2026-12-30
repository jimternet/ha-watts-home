"""Temperature and humidity sensors for Watts Home devices."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WattsHomeConfigEntry
from .api.models import SENSOR_KEYS
from .entity import WattsHomeEntity

_HUMIDITY = "humidity"
_STATE = "state"


async def async_setup_entry(
    hass: HomeAssistant, entry: WattsHomeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    known: set[tuple[str, str]] = set()

    @callback
    def _add_new_sensors() -> None:
        # Probes that report absent are skipped. An offline device reports no probes at all, so
        # checking on every poll adds its sensors as soon as it reconnects.
        entities: list[SensorEntity] = []
        for device_id, device in coordinator.data.devices.items():
            for key in SENSOR_KEYS:
                if (device_id, key) not in known and device.sensor_value(key) is not None:
                    known.add((device_id, key))
                    entities.append(WattsTemperatureSensor(coordinator, device_id, key))
            if (device_id, _HUMIDITY) not in known and device.humidity is not None:
                known.add((device_id, _HUMIDITY))
                entities.append(WattsHumiditySensor(coordinator, device_id))
            if (device_id, _STATE) not in known and device.is_snowmelt and device.operating_state is not None:
                known.add((device_id, _STATE))
                entities.append(WattsSnowmeltStateSensor(coordinator, device_id))
        if entities:
            async_add_entities(entities)

    _add_new_sensors()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_sensors))


class WattsTemperatureSensor(WattsHomeEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, device_id: str, key: str) -> None:
        super().__init__(coordinator, device_id)
        self._key = key
        self._attr_unique_id = f"{device_id}_{key.lower()}_temperature"
        self._attr_name = f"{key} temperature"

    @property
    def native_unit_of_measurement(self) -> str:
        return UnitOfTemperature.CELSIUS if self.device.temp_unit == "C" else UnitOfTemperature.FAHRENHEIT

    @property
    def native_value(self) -> float | None:
        return self.device.sensor_value(self._key)


class WattsHumiditySensor(WattsHomeEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_name = "Humidity"

    def __init__(self, coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_humidity"

    @property
    def native_value(self) -> float | None:
        return self.device.humidity


class WattsSnowmeltStateSensor(WattsHomeEntity, SensorEntity):
    """What a snowmelt control is doing: Off, Idle, Storm, Melt..."""

    _attr_name = "State"
    _attr_icon = "mdi:snowflake-melt"

    def __init__(self, coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_state"

    @property
    def native_value(self) -> str | None:
        return self.device.operating_state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"substate": self.device.operating_substate}
