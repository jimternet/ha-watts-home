"""Diagnostics download: the raw API JSON with tokens and addresses redacted.

Settings → Devices & services → Watts Home → ⋮ → Download diagnostics. Use it to check the
real response shapes against what models.py expects.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import WattsHomeConfigEntry

TO_REDACT = {
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "address",
    "addressLine1",
    "addressLine2",
    "address2",
    "city",
    "postalCode",
    "zipcode",
    "email",
    "emailAddress",
    "phoneNumber",
    "ownerId",
    "requestingUser",
    "state_province",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: WattsHomeConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data.data
    return async_redact_data(
        {
            "locations": [loc.raw for loc in data.locations.values()],
            "devices": [dev.raw for dev in data.devices.values()],
        },
        TO_REDACT,
    )
