"""Settings with a list of choices on snowmelt controls."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WattsHomeConfigEntry
from .entity import WattsHomeEntity


@dataclass(frozen=True, kw_only=True)
class WattsSelectDescription(SelectEntityDescription):
    setting: str


SELECTS = (
    WattsSelectDescription(key="sensitivity", name="Snow sensor sensitivity", setting="Sensitivity"),
    # "Auto" lets the control decide; "On" uses the Warm weather shutdown temperature.
    WattsSelectDescription(key="warm_weather_shutdown_mode", name="Warm weather shutdown", setting="WWSDEnable"),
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
            for description in SELECTS:
                if (device_id, description.key) not in known and device.setting_value(description.setting) is not None:
                    known.add((device_id, description.key))
                    entities.append(WattsSettingSelect(coordinator, device_id, description))
        if entities:
            async_add_entities(entities)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class WattsSettingSelect(WattsHomeEntity, SelectEntity):
    entity_description: WattsSelectDescription
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, device_id: str, description: WattsSelectDescription) -> None:
        super().__init__(coordinator, device_id)
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def available(self) -> bool:
        # The control marks a setting inactive when it doesn't apply, e.g. the idle temperature while idling is off.
        return super().available and self.device.setting_active(self.entity_description.setting)

    @property
    def options(self) -> list[str]:
        return self.device.setting_options(self.entity_description.setting)

    @property
    def current_option(self) -> str | None:
        value = self.device.setting_value(self.entity_description.setting)
        return value if value in self.options else None

    async def async_select_option(self, option: str) -> None:
        await self._run(self.coordinator.client.set_setting(self._device_id, self.entity_description.setting, option))
