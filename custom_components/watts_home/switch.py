"""Manual melt and on/off settings on snowmelt controls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WattsHomeConfigEntry
from .entity import WattsHomeEntity


@dataclass(frozen=True, kw_only=True)
class WattsSwitchDescription(SwitchEntityDescription):
    setting: str
    on_value: str = "On"
    off_value: str = "Off"


SWITCHES = (
    # On starts a manual melt, which the control ends by itself. That can be well past its Manual melt time: with
    # a wet snow sensor, a 671 kept melting until the sensor dried, plus its Added melt time. This follows the
    # manual setting only. Use the State sensor to see automatic melting. After a manual stop, the control
    # won't start automatically until its snow sensor has dried (State has substate "Stop" meanwhile).
    WattsSwitchDescription(
        key="manual_melt",
        name="Manual melt",
        icon="mdi:snowflake-melt",
        setting="MeltMan",
        on_value="Melt",
        off_value="Stop",
    ),
    WattsSwitchDescription(
        key="storm", name="Storm preheat", setting="StormEnable", entity_category=EntityCategory.CONFIG
    ),
    WattsSwitchDescription(key="idling", name="Idling", setting="IdleEnable", entity_category=EntityCategory.CONFIG),
    WattsSwitchDescription(
        key="cold_weather_cutoff_enabled",
        name="Cold weather cutoff",
        setting="CWCOEnable",
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: WattsHomeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    known: set[tuple[str, str]] = set()

    @callback
    def _add_new() -> None:
        # Checked on every poll, so a device that was offline at startup gets its entities when it returns.
        entities = []
        for device_id, device in coordinator.data.devices.items():
            if not device.is_snowmelt:
                continue
            for description in SWITCHES:
                if (device_id, description.key) not in known and device.setting_value(description.setting) is not None:
                    known.add((device_id, description.key))
                    entities.append(WattsSettingSwitch(coordinator, device_id, description))
        if entities:
            async_add_entities(entities)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class WattsSettingSwitch(WattsHomeEntity, SwitchEntity):
    entity_description: WattsSwitchDescription

    def __init__(self, coordinator, device_id: str, description: WattsSwitchDescription) -> None:
        super().__init__(coordinator, device_id)
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def available(self) -> bool:
        # The control marks a setting inactive when it doesn't apply, e.g. the idle temperature while idling is off.
        return super().available and self.device.setting_active(self.entity_description.setting)

    @property
    def is_on(self) -> bool | None:
        value = self.device.setting_value(self.entity_description.setting)
        return None if value is None else str(value).lower() == self.entity_description.on_value.lower()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._send(self.entity_description.on_value)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._send(self.entity_description.off_value)

    async def _send(self, value: str) -> None:
        await self._run(self.coordinator.client.set_setting(self._device_id, self.entity_description.setting, value))
