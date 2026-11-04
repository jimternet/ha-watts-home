"""Layer 2: sign-in config flow (TESTING.md F1–F8)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.watts_home.api import (
    TokenSet,
    WattsHomeAuthError,
    WattsHomeConnectionError,
    WattsHomeRateLimitError,
)
from custom_components.watts_home.api.const import REDIRECT_URI
from custom_components.watts_home.const import CONF_REDIRECT_URL, CONF_SCAN_INTERVAL, CONF_TOKEN, DOMAIN

from .conftest import USER_OID, token_dict

EXCHANGE = "custom_components.watts_home.config_flow.exchange_code"


def _state(result) -> str:
    return parse_qs(urlparse(result["description_placeholders"]["auth_url"]).query)["state"][0]


def _paste(result, code: str = "the-code") -> dict:
    return {CONF_REDIRECT_URL: f"{REDIRECT_URI}/?state={_state(result)}&code={code}"}


@pytest.fixture
def exchange():
    with patch(EXCHANGE, AsyncMock(return_value=TokenSet.from_dict(token_dict()))) as mock:
        yield mock


@pytest.fixture(autouse=True)
def no_setup():
    """Don't run the real entry setup after the flow creates an entry."""
    with patch("custom_components.watts_home.async_setup_entry", return_value=True):
        yield


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})


async def test_f1_form_has_sign_in_link(hass: HomeAssistant):
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    url = result["description_placeholders"]["auth_url"]
    assert url.startswith("https://login.watts.io/") and "code_challenge=" in url


async def test_f2_success_creates_entry(hass: HomeAssistant, mock_api, exchange):
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _paste(result))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Watts Home"
    assert result["result"].unique_id == USER_OID
    assert result["data"][CONF_TOKEN]["refresh_token"] == "refresh-1"
    assert exchange.await_args.args[1] == "the-code"  # (session, code, verifier)


async def test_f2_accepts_chrome_console_line(hass: HomeAssistant, mock_api, exchange):
    result = await _start(hass)
    line = f"authorize?…:1 Failed to launch '{REDIRECT_URI}/?state={_state(result)}&code=abc' because …"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_REDIRECT_URL: line})
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (WattsHomeAuthError("AADB2C90080"), "invalid_auth"),
        (WattsHomeConnectionError("down"), "cannot_connect"),
        (WattsHomeRateLimitError("429", retry_after=60), "rate_limited"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_f3_f4_f5_errors_then_recover(hass: HomeAssistant, mock_api, error, key):
    with patch(EXCHANGE, AsyncMock(side_effect=error)):
        result = await _start(hass)
        first_link = result["description_placeholders"]["auth_url"]
        result = await hass.config_entries.flow.async_configure(result["flow_id"], _paste(result))
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": key}
    assert result["description_placeholders"]["auth_url"] != first_link  # fresh PKCE for the retry

    with patch(EXCHANGE, AsyncMock(return_value=TokenSet.from_dict(token_dict()))):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], _paste(result))
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_f3_stale_state_is_invalid_auth(hass: HomeAssistant, mock_api, exchange):
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REDIRECT_URL: f"{REDIRECT_URI}/?state=old-attempt&code=x"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    exchange.assert_not_awaited()


async def test_f6_already_configured(hass: HomeAssistant, config_entry, mock_api, exchange):
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _paste(result))
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_f7_reauth_replaces_tokens(hass: HomeAssistant, config_entry, mock_api):
    new = token_dict()
    new["refresh_token"] = "refresh-NEW"
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    with patch(EXCHANGE, AsyncMock(return_value=TokenSet.from_dict(new))):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], _paste(result))
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_TOKEN]["refresh_token"] == "refresh-NEW"


async def test_f8_reauth_different_account(hass: HomeAssistant, config_entry, mock_api):
    result = await config_entry.start_reauth_flow(hass)
    with patch(EXCHANGE, AsyncMock(return_value=TokenSet.from_dict(token_dict(oid="someone-else")))):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], _paste(result))
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "unique_id_mismatch"
    assert config_entry.data[CONF_TOKEN]["refresh_token"] == "refresh-1"


async def test_o1_options_flow_sets_interval(hass: HomeAssistant, config_entry):
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SCAN_INTERVAL: 300})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {CONF_SCAN_INTERVAL: 300}


@pytest.mark.parametrize("value", [30, 601])
async def test_o2_options_flow_rejects_out_of_range(hass: HomeAssistant, config_entry, value):
    import voluptuous as vol

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SCAN_INTERVAL: value})
