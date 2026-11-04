"""Base entity for Watts Home devices."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import WattsDevice
from .const import DOMAIN
from .coordinator import WattsHomeCoordinator


class WattsHomeEntity(CoordinatorEntity[WattsHomeCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: WattsHomeCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        device = self.device
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device.name if device else device_id,
            manufacturer="Watts",
            model=device.model_name if device else None,
        )

    @property
    def device(self) -> WattsDevice | None:
        return self.coordinator.data.devices.get(self._device_id)

    @property
    def available(self) -> bool:
        device = self.device
        return super().available and device is not None and not device.is_offline
