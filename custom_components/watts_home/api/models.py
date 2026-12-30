"""Typed read-only views over the raw JSON the Watts Home API returns.

The app deserializes responses case-insensitively, so these helpers also ignore key casing.
Field names and meanings come from WattsHome.MAUI.Data.Models.Device.* in the decompiled app.
Raw dicts are kept so callers can reach fields this module doesn't wrap yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# DeviceModel enum (WattsHome.MAUI.Data.Enums.DeviceModel)
DEVICE_MODELS: dict[int, str] = {
    3: "tekmar Snowmelt 670",
    4: "tekmar Snowmelt 671",
    5: "SunStat Thermostat",
    6: "tekmar Thermostat 561",
    7: "tekmar Thermostat 562",
    8: "tekmar Thermostat 563",
    13: "SunStat Gen IV",
    14: "tekmar Thermostat 564",
    15: "SunStat Core Plus",
    17: "SunStat Baseboard",
    18: "tekmar Setpoint Control 170",
}
SNOWMELT_MODELS = {3, 4}
# Models whose setpoint limits come from Target.Min/Max (DeviceServiceBase.GetBaseDevice → SG3/SG4/SG5/BaseBoard)
TARGET_RANGE_MODELS = {5, 13, 15, 17}
SETPOINT_CONTROL_MODEL = 18
# Energy usage unit per model (DeviceModelToUsageUnitConverter)
KWH_USAGE_MODELS = {13, 15, 17}

# Sensors keys and DeviceStatusSetting.Status values
SENSOR_KEYS = ("Room", "Floor", "Outdoor", "Slab", "Water")
SENSOR_OK = "Okay"


def ci_get(data: Any, key: str, default: Any = None) -> Any:
    """Case-insensitive dict lookup."""
    if not isinstance(data, dict):
        return default
    if key in data:
        return data[key]
    lower = key.lower()
    for k, v in data.items():
        if isinstance(k, str) and k.lower() == lower:
            return v
    return default


def ci_path(data: Any, *keys: str) -> Any:
    for key in keys:
        data = ci_get(data, key)
        if data is None:
            return None
    return data


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


@dataclass
class WattsLocation:
    raw: dict[str, Any]

    @property
    def id(self) -> str:
        return str(ci_get(self.raw, "locationId") or ci_get(self.raw, "id"))

    @property
    def name(self) -> str:
        return ci_get(self.raw, "name") or "Watts location"

    @property
    def is_away(self) -> bool:
        # AwayState enum: 0 = Home, 1 = Away (may arrive as an int or a string)
        state = ci_get(self.raw, "awayState")
        return state in (1, "1", "Away", "away")

    @property
    def supports_away(self) -> bool:
        return bool(ci_get(self.raw, "supportsAway"))


@dataclass
class WattsDevice:
    raw: dict[str, Any]

    # identity ---------------------------------------------------------------
    @property
    def id(self) -> str:
        return str(ci_get(self.raw, "deviceId") or ci_get(self.raw, "id"))

    @property
    def name(self) -> str:
        return ci_get(self.raw, "name") or "Watts device"

    @property
    def location_id(self) -> str | None:
        # /Location/{id}/Devices nests it: {"location": {"locationId": ...}}
        return ci_get(self.raw, "locationId") or ci_path(self.raw, "location", "locationId")

    @property
    def is_connected(self) -> bool | None:
        value = ci_get(self.raw, "isConnected")
        return value if isinstance(value, bool) else None

    @property
    def model_id(self) -> int | None:
        value = ci_get(self.raw, "modelId")
        return value if isinstance(value, int) else None

    @property
    def model_name(self) -> str:
        if self.model_id in DEVICE_MODELS:
            return DEVICE_MODELS[self.model_id]
        return ci_get(self.raw, "deviceType") or "Unknown Watts device"

    @property
    def data(self) -> dict[str, Any]:
        return ci_get(self.raw, "data") or {}

    # status -----------------------------------------------------------------
    @property
    def is_offline(self) -> bool:
        # The API's isConnected flag, else the app's rule (ThermostatBase.IsOffline => Data.Schedule == null)
        if self.is_connected is False:
            return True
        if self.is_snowmelt:
            # Snowmelt controls never report a Schedule, so the thermostat rule would always say offline.
            return not self.data
        return ci_get(self.data, "Schedule") is None

    @property
    def is_snowmelt(self) -> bool:
        return self.model_id in SNOWMELT_MODELS

    @property
    def is_thermostat(self) -> bool:
        return not self.is_snowmelt and ci_get(self.data, "Mode") is not None

    @property
    def temp_unit(self) -> str:
        """'F' or 'C'."""
        return ci_path(self.data, "TempUnits", "Val") or "F"

    # mode -------------------------------------------------------------------
    @property
    def mode(self) -> str | None:
        return ci_path(self.data, "Mode", "Val")

    @property
    def mode_options(self) -> list[str]:
        return list(ci_path(self.data, "Mode", "Enum") or [])

    @property
    def operating_state(self) -> str | None:
        """State.Op: Off, Auto, Heat, Cool, Emer, Idle, Storm, Melt, Override, Unknown."""
        return ci_path(self.data, "State", "Op")

    @property
    def operating_substate(self) -> Any:
        return ci_path(self.data, "State", "Sub")

    @property
    def fan_mode(self) -> str | None:
        return ci_path(self.data, "Fan", "Val")

    @property
    def fan_options(self) -> list[str]:
        return list(ci_path(self.data, "Fan", "Enum") or [])

    # targets ----------------------------------------------------------------
    @property
    def heat_setpoint(self) -> float | None:
        return _num(ci_path(self.data, "Target", "Heat"))

    @property
    def cool_setpoint(self) -> float | None:
        return _num(ci_path(self.data, "Target", "Cool"))

    @property
    def hold_active(self) -> bool:
        return bool(ci_path(self.data, "Target", "Hold"))

    @property
    def target_sensor(self) -> str | None:
        return ci_path(self.data, "Target", "Sensor")

    @property
    def schedule_enabled(self) -> bool:
        return ci_path(self.data, "SchedEnable", "Val") == "On"

    def _range(self, prefix: str) -> tuple[float | None, float | None]:
        """Setpoint limits, chosen per model the way the app does (GetHeatRange/GetCoolRange overrides)."""
        sched = ci_get(self.data, "Schedule")
        target = ci_get(self.data, "Target")
        if self.model_id in TARGET_RANGE_MODELS:  # DeviceThermostatSG3/SG4/SG5/BaseBoard
            pair = (ci_get(target, "Min"), ci_get(target, "Max"))
        elif self.model_id == SETPOINT_CONTROL_MODEL:  # DeviceSetpointControl170
            pair = (ci_get(target, f"{prefix}MinLimit"), ci_get(target, f"{prefix}MaxLimit"))
        else:  # ThermostatBase default (tekmar)
            pair = (ci_get(sched, f"{prefix}Min"), ci_get(sched, f"{prefix}Max"))
        return _num(pair[0]), _num(pair[1])

    @property
    def heat_range(self) -> tuple[float | None, float | None]:
        return self._range("Heat")

    @property
    def cool_range(self) -> tuple[float | None, float | None]:
        return self._range("Cool")

    @property
    def temp_step(self) -> float | None:
        step = _num(ci_path(self.data, "Schedule", "TempSteps"))
        return step if step is not None else _num(ci_path(self.data, "Target", "Steps"))

    @property
    def energy(self) -> dict[str, Any]:
        """Data.Energy, e.g. {"Heat": {"Daily": [...7], "Monthly": [...12]}}. See usage_unit."""
        return ci_get(self.data, "Energy") or {}

    @property
    def usage_unit(self) -> str:
        """'kWh' or 'h', per the app's DeviceModelToUsageUnitConverter."""
        return "kWh" if self.model_id in KWH_USAGE_MODELS else "h"

    # sensors ----------------------------------------------------------------
    def sensor_value(self, key: str) -> float | None:
        """Temperature for Room/Floor/Outdoor/Slab/Water, or None when absent or faulted."""
        sensor = ci_path(self.data, "Sensors", key)
        if not isinstance(sensor, dict):
            return None
        status = ci_get(sensor, "Status")
        if status is not None and status != SENSOR_OK:
            return None
        return _num(ci_get(sensor, "Val"))

    @property
    def available_sensors(self) -> list[str]:
        return [k for k in SENSOR_KEYS if self.sensor_value(k) is not None]

    @property
    def humidity(self) -> float | None:
        sensor = ci_path(self.data, "Sensors", "RH")
        return _num(ci_get(sensor, "Val")) if isinstance(sensor, dict) else None

    @property
    def current_temperature(self) -> float | None:
        """Reading from the sensor the thermostat controls on, falling back to room, then floor."""
        preferred = self.target_sensor
        if preferred:
            for key in SENSOR_KEYS:
                if key.lower() == str(preferred).lower():
                    value = self.sensor_value(key)
                    if value is not None:
                        return value
        return self.sensor_value("Room") or self.sensor_value("Floor")

    # snowmelt ---------------------------------------------------------------
    @property
    def surface_wet(self) -> bool | None:
        """Snow/ice sensor: True when wet, False when dry, None when absent, faulted or not reported.

        Snowmelt controls report Sensors.Water.Val as text ("Wet" / "Dry", seen on a 671).
        """
        water = ci_path(self.data, "Sensors", "Water")
        if not self.is_snowmelt or ci_get(water, "Status") != SENSOR_OK:
            return None
        return {"wet": True, "dry": False}.get(str(ci_get(water, "Val")).lower())

    def setting_active(self, key: str) -> bool:
        """Whether the device offers a setting ({"Active": 1, "Val": ...})."""
        return bool(ci_path(self.data, key, "Active"))

    def setting_value(self, key: str) -> Any:
        return ci_path(self.data, key, "Val")

    def setting_number(self, key: str) -> float | None:
        return _num(self.setting_value(key))

    def setting_range(self, key: str) -> tuple[float | None, float | None]:
        setting = ci_get(self.data, key)
        return _num(ci_get(setting, "Min")), _num(ci_get(setting, "Max"))

    def setting_step(self, key: str) -> float | None:
        return _num(ci_path(self.data, key, "Steps"))

    def setting_options(self, key: str) -> list[str]:
        return list(ci_path(self.data, key, "Enum") or [])
