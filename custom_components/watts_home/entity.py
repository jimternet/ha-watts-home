"""Base entity for Watts Home devices."""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import WattsDevice, WattsHomeError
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

    async def _run(self, coro) -> None:
        """Send a command, show the reply right away, then poll."""
        try:
            updated = await coro
        except WattsHomeError as err:
            raise HomeAssistantError(f"Watts Home command failed: {err}") from err
        self.coordinator.poll_faster()
        self.coordinator.apply_device_update(updated)
        await self.coordinator.async_request_refresh()
