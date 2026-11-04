"""Live tests L1–L7 (see TESTING.md). Every write is restored in a finally block."""

from __future__ import annotations

import time

import pytest

from custom_components.watts_home.api import WattsDevice, WattsHomeClient

from .conftest import opt_in, wait_for

pytestmark = pytest.mark.live


async def test_l1_token_refresh(client: WattsHomeClient):
    before = client._tokens.tokens.access_token
    await client._tokens.async_refresh()
    assert client._tokens.tokens.access_token != before
    assert client._tokens.tokens.expires_at > time.time() + 300
    assert client._tokens.tokens.refresh_token


async def test_l2_read_everything(client: WattsHomeClient):
    locations = await client.get_locations()
    assert locations, "account has no locations"
    for loc in locations:
        assert loc.id and loc.name
        for dev in await client.get_location_devices(loc.id):
            assert dev.id and dev.name and dev.location_id == loc.id
            assert dev.model_id is not None, f"unknown model for {dev.name}: {dev.raw.get('modelNumber')}"


async def test_l3_device_values_sane(client: WattsHomeClient, thermostat: WattsDevice):
    d = thermostat
    assert d.temp_unit in ("F", "C")
    assert d.mode in d.mode_options
    low, high = d.heat_range
    assert low is not None and high is not None and low < high
    assert d.heat_setpoint is not None and low <= d.heat_setpoint <= high
    assert d.current_temperature is not None
    assert d.temp_step and d.temp_step > 0
    # Device GET agrees with the location list
    single = await client.get_device(d.id)
    assert single.heat_setpoint == d.heat_setpoint and single.mode == d.mode


async def test_l4_setpoint_round_trip(client: WattsHomeClient, thermostat: WattsDevice):
    if (thermostat.mode or "").lower() not in ("heat", "auto", "emer"):
        pytest.skip(f"thermostat is in {thermostat.mode}; L4 needs a heating mode")
    original = thermostat.heat_setpoint
    low, high = thermostat.heat_range
    step = thermostat.temp_step or 1
    target = original + step if original + step <= high else original - step
    try:
        await client.set_temperature(thermostat, heat=target)
        dev = await wait_for(client, thermostat.id, lambda d: d.heat_setpoint == target or d.hold_active)
        if thermostat.schedule_enabled:
            assert dev.hold_active, "schedule on: change should become a hold"
        else:
            assert dev.heat_setpoint == target
    finally:
        now = await client.get_device(thermostat.id)
        if thermostat.schedule_enabled and now.hold_active and not thermostat.hold_active:
            await client.cancel_hold(now)
        elif now.heat_setpoint != original:
            await client.set_temperature(now, heat=original)
    restored = await wait_for(client, thermostat.id, lambda d: d.heat_setpoint == original)
    assert restored.heat_setpoint == original


@opt_in("WATTS_LIVE_MODE")
async def test_l5_mode_round_trip(client: WattsHomeClient, thermostat: WattsDevice):
    original = thermostat.mode
    off = next((m for m in thermostat.mode_options if m.lower() == "off"), None)
    if not off or original == off:
        pytest.skip("needs a device that is on and offers Off")
    try:
        await client.set_mode(thermostat.id, off)
        dev = await wait_for(client, thermostat.id, lambda d: d.mode == off)
        assert dev.mode == off
    finally:
        await client.set_mode(thermostat.id, original)
    assert (await wait_for(client, thermostat.id, lambda d: d.mode == original)).mode == original


@opt_in("WATTS_LIVE_SCHEDULE")
async def test_l6_schedule_hold_resume(client: WattsHomeClient, thermostat: WattsDevice):
    original_schedule = thermostat.schedule_enabled
    original_setpoint = thermostat.heat_setpoint
    try:
        if not original_schedule:
            await client.set_schedule_enabled(thermostat.id, True)
        dev = await wait_for(client, thermostat.id, lambda d: d.schedule_enabled)
        assert dev.schedule_enabled
        low, high = dev.heat_range
        target = dev.heat_setpoint + 1 if dev.heat_setpoint + 1 <= high else dev.heat_setpoint - 1
        await client.set_temperature(dev, heat=target)
        held = await wait_for(client, thermostat.id, lambda d: d.hold_active)
        assert held.hold_active and held.heat_setpoint == target
        await client.cancel_hold(held)
        resumed = await wait_for(client, thermostat.id, lambda d: not d.hold_active)
        assert not resumed.hold_active
    finally:
        now = await client.get_device(thermostat.id)
        if now.hold_active:
            await client.cancel_hold(now)
        if not original_schedule:
            await client.set_schedule_enabled(thermostat.id, False)
            now = await wait_for(client, thermostat.id, lambda d: not d.schedule_enabled)
            if now.heat_setpoint != original_setpoint:
                await client.set_temperature(now, heat=original_setpoint)
    final = await wait_for(
        client, thermostat.id,
        lambda d: d.schedule_enabled == original_schedule and d.heat_setpoint == original_setpoint,
    )
    assert final.schedule_enabled == original_schedule
    assert final.heat_setpoint == original_setpoint


@opt_in("WATTS_LIVE_AWAY")
async def test_l7_location_away_round_trip(client: WattsHomeClient, thermostat: WattsDevice):
    loc = await client.get_location(thermostat.location_id)
    if not loc.supports_away:
        pytest.skip("location doesn't support away")
    original = loc.is_away
    try:
        await client.set_location_away(loc.id, not original)
        assert (await client.get_location(loc.id)).is_away is (not original)
    finally:
        await client.set_location_away(loc.id, original)
    assert (await client.get_location(loc.id)).is_away is original
