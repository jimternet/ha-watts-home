"""Polling coordinator: one cloud fetch for all locations and devices."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import WattsDevice, WattsHomeAuthError, WattsHomeClient, WattsHomeError, WattsLocation
from .const import DOMAIN, UPDATE_INTERVAL

_LOGGER = logging.getLogger(__name__)


@dataclass
class WattsHomeData:
    locations: dict[str, WattsLocation] = field(default_factory=dict)
    devices: dict[str, WattsDevice] = field(default_factory=dict)


class WattsHomeCoordinator(DataUpdateCoordinator[WattsHomeData]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: WattsHomeClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
            config_entry=entry,
        )
        self.client = client

    async def _async_update_data(self) -> WattsHomeData:
        try:
            data = WattsHomeData()
            for location in await self.client.get_locations():
                data.locations[location.id] = location
                for device in await self.client.get_location_devices(location.id):
                    data.devices[device.id] = device
            return data
        except WattsHomeAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except WattsHomeError as err:
            raise UpdateFailed(str(err)) from err

    def apply_device_update(self, device: WattsDevice | None) -> None:
        """Merge a device returned by a PATCH so the UI updates before the next poll."""
        if device is None or self.data is None or device.id not in self.data.devices:
            return
        # PATCH responses may omit fields the list endpoint returns, so overlay instead of replacing.
        merged = {**self.data.devices[device.id].raw, **device.raw}
        self.data.devices[device.id] = WattsDevice(merged)
        self.async_set_updated_data(self.data)
