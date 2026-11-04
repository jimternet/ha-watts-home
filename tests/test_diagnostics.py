"""Layer 2: diagnostics redaction (TESTING.md D1)."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry


async def test_d1_redacts_secrets_and_address(hass: HomeAssistant, hass_client, init_integration):
    diag = await get_diagnostics_for_config_entry(hass, hass_client, init_integration)
    text = json.dumps(diag)
    for secret in ("refresh-1", "1 Test St", "Testville", "owner-1"):
        assert secret not in text
    assert {d["deviceId"] for d in diag["devices"]} == {"dev-sunstat", "dev-tekmar", "dev-170", "dev-snow"}
    assert diag["locations"][0]["address"] == "**REDACTED**"
    sunstat = next(d for d in diag["devices"] if d["deviceId"] == "dev-sunstat")
    assert sunstat["data"]["Target"]["Heat"] == 70
