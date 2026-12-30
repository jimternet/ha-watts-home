"""Temperatures and run times on snowmelt controls."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WattsHomeConfigEntry
from .entity import WattsHomeEntity

TIME_STEP = 30  # minutes; the API gives no step for times


@dataclass(frozen=True, kw_only=True)
class WattsNumberDescription(NumberEntityDescription):
    setting: str
    is_time: bool = False


NUMBERS = (
    WattsNumberDescription(key="melt_temperature", name="Melt temperature", setting="Melt"),
    WattsNumberDescription(key="idle_temperature", name="Idle temperature", setting="Idle"),
    WattsNumberDescription(key="storm_temperature", name="Storm temperature", setting="Storm"),
    WattsNumberDescription(key="warm_weather_shutdown", name="Warm weather shutdown temperature", setting="WWSD"),
    WattsNumberDescription(key="cold_weather_cutoff", name="Cold weather cutoff temperature", setting="CWCO"),
    WattsNumberDescription(key="manual_melt_time", name="Manual melt time", setting="MeltManTime", is_time=True),
    WattsNumberDescription(key="added_melt_time", name="Added melt time", setting="MeltAddTime", is_time=True),
    WattsNumberDescription(key="storm_run_time", name="Storm run time", setting="StormRunTime", is_time=True),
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
            for description in NUMBERS:
                if (device_id, description.key) not in known and device.setting_value(description.setting) is not None:
                    known.add((device_id, description.key))
                    entities.append(WattsSettingNumber(coordinator, device_id, description))
        if entities:
            async_add_entities(entities)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class WattsSettingNumber(WattsHomeEntity, NumberEntity):
    entity_description: WattsNumberDescription
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, device_id: str, description: WattsNumberDescription) -> None:
        super().__init__(coordinator, device_id)
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def available(self) -> bool:
        # The control marks a setting inactive when it doesn't apply, e.g. the idle temperature while idling is off.
        return super().available and self.device.setting_active(self.entity_description.setting)

    @property
    def device_class(self) -> NumberDeviceClass:
        return NumberDeviceClass.DURATION if self.entity_description.is_time else NumberDeviceClass.TEMPERATURE

    @property
    def native_unit_of_measurement(self) -> str:
        if self.entity_description.is_time:
            return UnitOfTime.MINUTES
        return UnitOfTemperature.CELSIUS if self.device.temp_unit == "C" else UnitOfTemperature.FAHRENHEIT

    @property
    def native_min_value(self) -> float:
        low = self.device.setting_range(self.entity_description.setting)[0]
        return low if low is not None else super().native_min_value

    @property
    def native_max_value(self) -> float:
        high = self.device.setting_range(self.entity_description.setting)[1]
        return high if high is not None else super().native_max_value

    @property
    def native_step(self) -> float:
        if self.entity_description.is_time:
            return TIME_STEP
        return self.device.setting_step(self.entity_description.setting) or 1

    @property
    def native_value(self) -> float | None:
        return self.device.setting_number(self.entity_description.setting)

    async def async_set_native_value(self, value: float) -> None:
        await self._run(self.coordinator.client.set_setting(self._device_id, self.entity_description.setting, value))
