"""Live tests against the real Watts cloud (TESTING.md layer 3). Opt-in only.

    WATTS_LIVE=1 .venv/bin/python -m pytest -p no:homeassistant tests_live -v

Needs ~/.config/watts_home/token.json from `scripts/watts_cli.py login`.
Optional: WATTS_LIVE_DEVICE=<deviceId> (default: first online thermostat),
WATTS_LIVE_MODE=1, WATTS_LIVE_SCHEDULE=1, WATTS_LIVE_AWAY=1 to enable the riskier write tests.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import aiohttp
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.watts_home.api import TokenManager, TokenSet, WattsDevice, WattsHomeClient  # noqa: E402

TOKEN_FILE = Path(os.environ.get("WATTS_TOKEN_FILE", Path.home() / ".config" / "watts_home" / "token.json"))


def pytest_collection_modifyitems(config, items):
    if os.environ.get("WATTS_LIVE") != "1":
        skip = pytest.mark.skip(reason="live test: set WATTS_LIVE=1 to run against your real Watts account")
        for item in items:
            item.add_marker(skip)
    elif not TOKEN_FILE.exists():
        skip = pytest.mark.skip(reason=f"no token at {TOKEN_FILE}; run scripts/watts_cli.py login")
        for item in items:
            item.add_marker(skip)


def _save(tokens: TokenSet) -> None:
    TOKEN_FILE.write_text(json.dumps(tokens.as_dict(), indent=2))


@pytest.fixture
async def client():
    async with aiohttp.ClientSession() as session:
        tokens = TokenSet.from_dict(json.loads(TOKEN_FILE.read_text()))
        yield WattsHomeClient(session, TokenManager(session, tokens, _save))


@pytest.fixture
async def thermostat(client) -> WattsDevice:
    wanted = os.environ.get("WATTS_LIVE_DEVICE")
    for loc in await client.get_locations():
        for dev in await client.get_location_devices(loc.id):
            if (wanted and dev.id == wanted) or (not wanted and dev.is_thermostat and not dev.is_offline):
                return dev
    pytest.skip("no online thermostat found (or WATTS_LIVE_DEVICE not found)")


async def wait_for(client: WattsHomeClient, device_id: str, check, timeout: float = 30, every: float = 3) -> WattsDevice:
    """Poll the device until check(device) is true. Returns the last read either way."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        dev = await client.get_device(device_id)
        if check(dev) or asyncio.get_running_loop().time() >= deadline:
            return dev
        await asyncio.sleep(every)


def opt_in(var: str):
    return pytest.mark.skipif(os.environ.get(var) != "1", reason=f"changes device state; set {var}=1")
