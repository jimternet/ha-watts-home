"""The Watts Home integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import TokenManager, TokenSet, WattsHomeClient
from .const import CONF_TOKEN
from .coordinator import WattsHomeCoordinator, scan_interval

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

type WattsHomeConfigEntry = ConfigEntry[WattsHomeCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: WattsHomeConfigEntry) -> bool:
    session = async_get_clientsession(hass)

    def _persist_tokens(tokens: TokenSet) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKEN: tokens.as_dict()})

    manager = TokenManager(session, TokenSet.from_dict(entry.data[CONF_TOKEN]), _persist_tokens)
    coordinator = WattsHomeCoordinator(hass, entry, WattsHomeClient(session, manager))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: WattsHomeConfigEntry) -> None:
    """Apply a new poll interval. Token saves also land here, so only act on a real change."""
    coordinator = entry.runtime_data
    new = scan_interval(entry)
    if new != coordinator.base_interval:
        coordinator.base_interval = new
        if not coordinator.failures:
            coordinator.update_interval = coordinator.normal_interval


async def async_unload_entry(hass: HomeAssistant, entry: WattsHomeConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
