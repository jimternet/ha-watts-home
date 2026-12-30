"""Snow/ice sensor (wet or dry) on snowmelt controls."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WattsHomeConfigEntry
from .entity import WattsHomeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: WattsHomeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        # Checked on every poll, so a device that was offline at startup gets its entity when it returns.
        new = [
            device_id
            for device_id, device in coordinator.data.devices.items()
            if device_id not in known and device.surface_wet is not None
        ]
        if new:
            known.update(new)
            async_add_entities(WattsSnowSensor(coordinator, device_id) for device_id in new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class WattsSnowSensor(WattsHomeEntity, BinarySensorEntity):
    _attr_name = "Snow sensor"
    _attr_device_class = BinarySensorDeviceClass.MOISTURE

    def __init__(self, coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_snow_sensor"

    @property
    def is_on(self) -> bool | None:
        return self.device.surface_wet
