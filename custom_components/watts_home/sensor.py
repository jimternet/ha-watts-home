"""Temperature and humidity sensors for Watts Home devices."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WattsHomeConfigEntry
from .api.models import SENSOR_KEYS
from .entity import WattsHomeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: WattsHomeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    for device_id, device in coordinator.data.devices.items():
        for key in SENSOR_KEYS:
            # Sensors that report absent at startup are skipped.
            if device.sensor_value(key) is not None:
                entities.append(WattsTemperatureSensor(coordinator, device_id, key))
        if device.humidity is not None:
            entities.append(WattsHumiditySensor(coordinator, device_id))
    async_add_entities(entities)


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
