"""Config flow: browser sign-in with a pasted redirect address.

Watts registers only a custom-scheme redirect (msal<client-id>://auth) for its app, so Home
Assistant cannot receive the code automatically. The user opens the sign-in link, logs in,
and pastes the address the browser ends on (it starts with msal...://auth?code=...).
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    TokenManager,
    WattsHomeAuthError,
    WattsHomeClient,
    WattsHomeConnectionError,
    WattsHomeRateLimitError,
    build_authorize_url,
    exchange_code,
    extract_code,
    generate_pkce,
)
from .const import (
    CONF_REDIRECT_URL,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

SCHEMA = vol.Schema({vol.Required(CONF_REDIRECT_URL): str})


class WattsHomeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> WattsHomeOptionsFlow:
        return WattsHomeOptionsFlow()

    def __init__(self) -> None:
        self._new_attempt()

    def _new_attempt(self) -> None:
        """Create a fresh PKCE verifier, state, and sign-in link. Each code can be redeemed once."""
        self._verifier, challenge = generate_pkce()
        self._state = secrets.token_urlsafe(16)
        self._auth_url = build_authorize_url(challenge, self._state)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._async_sign_in("user", user_input)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._async_sign_in("reauth_confirm", user_input)

    async def _async_sign_in(self, step_id: str, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            try:
                code = extract_code(user_input[CONF_REDIRECT_URL], self._state)
                tokens = await exchange_code(session, code, self._verifier)
                locations = await WattsHomeClient(session, TokenManager(session, tokens)).get_locations()
            except WattsHomeAuthError as err:
                _LOGGER.warning("Watts Home sign-in failed: %s", err)
                errors["base"] = "invalid_auth"
            except WattsHomeRateLimitError:
                errors["base"] = "rate_limited"
            except WattsHomeConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during Watts Home sign-in")
                errors["base"] = "unknown"
            else:
                unique_id = tokens.subject or (locations[0].id if locations else None)
                await self.async_set_unique_id(unique_id)
                data = {CONF_TOKEN: tokens.as_dict()}
                if self.source == "reauth":
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="Watts Home", data=data)

            self._new_attempt()

        return self.async_show_form(
            step_id=step_id,
            data_schema=SCHEMA,
            errors=errors,
            description_placeholders={"auth_url": self._auth_url},
        )


class WattsHomeOptionsFlow(OptionsFlow):
    """How often to poll the Watts cloud."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        schema = vol.Schema(
            {
                vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                    vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
