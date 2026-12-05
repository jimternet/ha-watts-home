"""Thermostats as Home Assistant climate entities."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WattsHomeConfigEntry
from .api import WattsHomeError
from .entity import WattsHomeEntity

# Watts Mode.Val <-> HA. "Emer" (emergency/aux heat) is reported as HEAT and exposed as a preset.
WATTS_TO_HVAC = {
    "off": HVACMode.OFF,
    "heat": HVACMode.HEAT,
    "cool": HVACMode.COOL,
    "auto": HVACMode.HEAT_COOL,
    "emer": HVACMode.HEAT,
}
HVAC_TO_WATTS = {HVACMode.OFF: "off", HVACMode.HEAT: "heat", HVACMode.COOL: "cool", HVACMode.HEAT_COOL: "auto"}

# State.Op (DeviceOperatingState)
OP_TO_ACTION = {
    "heat": HVACAction.HEATING,
    "emer": HVACAction.HEATING,
    "cool": HVACAction.COOLING,
    "idle": HVACAction.IDLE,
    "off": HVACAction.OFF,
}

PRESET_EMERGENCY = "emergency_heat"
PRESET_NONE = "none"


async def async_setup_entry(
    hass: HomeAssistant, entry: WattsHomeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new_thermostats() -> None:
        # A device that is offline reports no data, so it can't be recognised as a thermostat yet.
        # Checking on every poll picks it up as soon as it reconnects.
        new = [
            device_id
            for device_id, device in coordinator.data.devices.items()
            if device_id not in known and device.is_thermostat
        ]
        if new:
            known.update(new)
            async_add_entities(WattsThermostat(coordinator, device_id) for device_id in new)

    _add_new_thermostats()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_thermostats))


class WattsThermostat(WattsHomeEntity, ClimateEntity):
    _attr_name = None  # use the device name

    def __init__(self, coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_climate"

    # helpers ----------------------------------------------------------------
    def _watts_mode(self, wanted: str) -> str | None:
        """Return the device's own spelling of a mode, or None if the device doesn't offer it."""
        for option in self.device.mode_options or [self.device.mode or ""]:
            if option.lower() == wanted:
                return option
        return None

    async def _run(self, coro) -> None:
        try:
            updated = await coro
        except WattsHomeError as err:
            raise HomeAssistantError(f"Watts Home command failed: {err}") from err
        self.coordinator.apply_device_update(updated)
        await self.coordinator.async_request_refresh()

    # state ------------------------------------------------------------------
    @property
    def temperature_unit(self) -> str:
        return UnitOfTemperature.CELSIUS if self.device.temp_unit == "C" else UnitOfTemperature.FAHRENHEIT

    @property
    def hvac_modes(self) -> list[HVACMode]:
        modes: list[HVACMode] = []
        for option in self.device.mode_options or [self.device.mode or "off"]:
            mode = WATTS_TO_HVAC.get(option.lower())
            if mode and mode not in modes:
                modes.append(mode)
        return modes or [HVACMode.OFF]

    @property
    def hvac_mode(self) -> HVACMode | None:
        return WATTS_TO_HVAC.get((self.device.mode or "").lower())

    @property
    def hvac_action(self) -> HVACAction | None:
        action = OP_TO_ACTION.get(str(self.device.operating_state or "").lower())
        # State.Op is "Off" when the output is off, even in Heat mode. That's idle, not off.
        if action == HVACAction.OFF and self.hvac_mode not in (None, HVACMode.OFF):
            return HVACAction.IDLE
        return action

    @property
    def preset_modes(self) -> list[str] | None:
        return [PRESET_NONE, PRESET_EMERGENCY] if self._watts_mode("emer") else None

    @property
    def preset_mode(self) -> str | None:
        if not self._watts_mode("emer"):
            return None
        return PRESET_EMERGENCY if (self.device.mode or "").lower() == "emer" else PRESET_NONE

    @property
    def supported_features(self) -> ClimateEntityFeature:
        features = ClimateEntityFeature.TURN_OFF | ClimateEntityFeature.TURN_ON
        mode = self.hvac_mode
        if mode == HVACMode.HEAT_COOL:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
        elif mode in (HVACMode.HEAT, HVACMode.COOL):
            features |= ClimateEntityFeature.TARGET_TEMPERATURE
        if self.device.fan_options:
            features |= ClimateEntityFeature.FAN_MODE
        if self.preset_modes:
            features |= ClimateEntityFeature.PRESET_MODE
        return features

    @property
    def current_temperature(self) -> float | None:
        return self.device.current_temperature

    @property
    def current_humidity(self) -> float | None:
        return self.device.humidity

    @property
    def target_temperature(self) -> float | None:
        if self.hvac_mode == HVACMode.COOL:
            return self.device.cool_setpoint
        if self.hvac_mode == HVACMode.HEAT:
            return self.device.heat_setpoint
        return None

    @property
    def target_temperature_low(self) -> float | None:
        return self.device.heat_setpoint if self.hvac_mode == HVACMode.HEAT_COOL else None

    @property
    def target_temperature_high(self) -> float | None:
        return self.device.cool_setpoint if self.hvac_mode == HVACMode.HEAT_COOL else None

    @property
    def min_temp(self) -> float:
        low = self.device.cool_range[0] if self.hvac_mode == HVACMode.COOL else self.device.heat_range[0]
        return low if low is not None else super().min_temp

    @property
    def max_temp(self) -> float:
        high = self.device.heat_range[1] if self.hvac_mode == HVACMode.HEAT else self.device.cool_range[1]
        if high is None:
            high = self.device.heat_range[1]
        return high if high is not None else super().max_temp

    @property
    def target_temperature_step(self) -> float | None:
        return self.device.temp_step or (0.5 if self.device.temp_unit == "C" else 1.0)

    @property
    def fan_modes(self) -> list[str] | None:
        return self.device.fan_options or None

    @property
    def fan_mode(self) -> str | None:
        return self.device.fan_mode

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.device
        return {
            "watts_mode": d.mode,
            "schedule_enabled": d.schedule_enabled,
            "hold_active": d.hold_active,
            "operating_state": d.operating_state,
            "operating_substate": d.operating_substate,
            "control_sensor": d.target_sensor,
            "model": d.model_name,
        }

    # commands ---------------------------------------------------------------
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        mode = self._watts_mode(HVAC_TO_WATTS[hvac_mode])
        if mode is None:
            raise HomeAssistantError(f"{self.device.name} does not support {hvac_mode}")
        await self._run(self.coordinator.client.set_mode(self._device_id, mode))

    async def async_turn_on(self) -> None:
        for wanted in ("auto", "heat", "cool"):
            if mode := self._watts_mode(wanted):
                await self._run(self.coordinator.client.set_mode(self._device_id, mode))
                return

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        target = "emer" if preset_mode == PRESET_EMERGENCY else "heat"
        if mode := self._watts_mode(target):
            await self._run(self.coordinator.client.set_mode(self._device_id, mode))

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._run(self.coordinator.client.set_fan_mode(self._device_id, fan_mode))

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (new_mode := kwargs.get(ATTR_HVAC_MODE)) is not None and new_mode != self.hvac_mode:
            await self.async_set_hvac_mode(new_mode)
        heat = cool = None
        if ATTR_TARGET_TEMP_LOW in kwargs or ATTR_TARGET_TEMP_HIGH in kwargs:
            heat, cool = kwargs.get(ATTR_TARGET_TEMP_LOW), kwargs.get(ATTR_TARGET_TEMP_HIGH)
        elif (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            if self.hvac_mode == HVACMode.COOL:
                cool = temp
            else:
                heat = temp
        await self._run(self.coordinator.client.set_temperature(self.device, heat=heat, cool=cool))
