"""Polling coordinator: one cloud fetch for all locations and devices."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import WattsDevice, WattsHomeAuthError, WattsHomeClient, WattsHomeError, WattsLocation
from .const import (
    ACTIVE_PERIOD,
    ACTIVE_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_BACKOFF,
    MAX_RETRY_AFTER,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class WattsHomeData:
    locations: dict[str, WattsLocation] = field(default_factory=dict)
    devices: dict[str, WattsDevice] = field(default_factory=dict)


def scan_interval(entry: ConfigEntry) -> timedelta:
    return timedelta(seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))


class WattsHomeCoordinator(DataUpdateCoordinator[WattsHomeData]):
    """Polls the cloud, faster for a few minutes after a command, and backs off when it fails.

    Each failure doubles the interval (up to MAX_BACKOFF). A Retry-After from the server wins if
    it is longer (up to MAX_RETRY_AFTER). The first success returns to the normal interval.
    Polling stops entirely when sign-in fails: HA does not reschedule after ConfigEntryAuthFailed.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: WattsHomeClient) -> None:
        self.base_interval = scan_interval(entry)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=self.base_interval,
            config_entry=entry,
        )
        self.client = client
        self.failures = 0
        self._active_until: datetime | None = None

    @property
    def normal_interval(self) -> timedelta:
        """The interval to use while the cloud is reachable."""
        if self._active_until and dt_util.utcnow() < self._active_until:
            return min(self.base_interval, ACTIVE_SCAN_INTERVAL)
        return self.base_interval

    def poll_faster(self) -> None:
        """Poll faster for ACTIVE_PERIOD. Takes effect when the next refresh is scheduled."""
        self._active_until = dt_util.utcnow() + ACTIVE_PERIOD
        if not self.failures:  # never cut a backoff short
            self.update_interval = self.normal_interval

    async def _async_update_data(self) -> WattsHomeData:
        try:
            data = WattsHomeData()
            for location in await self.client.get_locations():
                data.locations[location.id] = location
                for device in await self.client.get_location_devices(location.id):
                    data.devices[device.id] = device
        except WattsHomeAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except WattsHomeError as err:
            self._back_off(getattr(err, "retry_after", None))
            raise UpdateFailed(f"{err} (next try in {int(self.update_interval.total_seconds())} s)") from err
        if self.failures:
            _LOGGER.info("Watts Home is reachable again; polling every %s", self.base_interval)
        self.failures = 0
        self.update_interval = self.normal_interval
        return data

    def _back_off(self, retry_after: float | None) -> None:
        self.failures += 1
        delay = min(self.base_interval * 2**self.failures, MAX_BACKOFF)
        if retry_after:
            delay = max(delay, min(timedelta(seconds=retry_after), MAX_RETRY_AFTER))
        self.update_interval = delay

    def apply_device_update(self, device: WattsDevice | None) -> None:
        """Merge a device returned by a PATCH so the UI updates before the next poll."""
        if device is None or self.data is None or device.id not in self.data.devices:
            return
        # PATCH responses may omit fields the list endpoint returns, so overlay instead of replacing.
        merged = {**self.data.devices[device.id].raw, **device.raw}
        self.data.devices[device.id] = WattsDevice(merged)
        self.async_set_updated_data(self.data)
