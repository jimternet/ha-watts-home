"""Layer 1: sign-in helpers and token management (TESTING.md A1–A10)."""

from __future__ import annotations

import base64
import hashlib
import time
from urllib.parse import parse_qs, urlparse

import aiohttp
import pytest

from custom_components.watts_home.api.auth import (
    TokenManager,
    TokenSet,
    build_authorize_url,
    exchange_code,
    extract_code,
    generate_pkce,
)
from custom_components.watts_home.api.const import API_APP, CLIENT_ID, REDIRECT_URI, TENANT, TOKEN_URL, USER_AGENT
from custom_components.watts_home.api.exceptions import (
    WattsHomeAuthError,
    WattsHomeConnectionError,
    WattsHomeRateLimitError,
)

from .conftest import make_jwt


def test_a1_pkce_pair():
    verifier, challenge = generate_pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected
    assert 43 <= len(verifier) <= 128
    assert generate_pkce()[0] != verifier


def test_a2_authorize_url():
    url = build_authorize_url("CHALLENGE", "STATE")
    parsed = urlparse(url)
    q = parse_qs(parsed.query)
    assert parsed.netloc == "login.watts.io"
    assert parsed.path.endswith("/b2c_1a_residential_unifiedsignuporsignin/oauth2/v2.0/authorize")
    assert q["client_id"] == [CLIENT_ID]
    assert q["redirect_uri"] == [REDIRECT_URI]
    assert q["code_challenge"] == ["CHALLENGE"] and q["code_challenge_method"] == ["S256"]
    assert q["state"] == ["STATE"] and q["response_type"] == ["code"]
    scopes = q["scope"][0].split()
    assert f"https://{TENANT}.onmicrosoft.com/{API_APP}/manage" in scopes and "offline_access" in scopes


@pytest.mark.parametrize(
    "pasted",
    [
        f"{REDIRECT_URI}/?state=st&trustFrameworkPolicy=B2C_1A_x&code=eyJ.a-_b.c",
        f"{REDIRECT_URI}?state=st&code=eyJ.a-_b.c",
        f"authorize?client_id=…:1 Failed to launch '{REDIRECT_URI}/?state=st&code=eyJ.a-_b.c' "
        "because the scheme does not have a registered handler.",
        f"  {REDIRECT_URI}/?state=st&code=eyJ.a-_b.c\n",
    ],
)
def test_a3_extract_code_formats(pasted):
    assert extract_code(pasted, "st") == "eyJ.a-_b.c"


def test_a3_bare_code():
    assert extract_code("  justthecode ") == "justthecode"


@pytest.mark.parametrize(
    ("pasted", "message"),
    [
        (f"{REDIRECT_URI}/?state=other&code=x", "different sign-in"),
        (f"{REDIRECT_URI}/?error=access_denied&error_description=cancelled", "access_denied"),
        (f"{REDIRECT_URI}/?state=st", "No authorization code"),
        ("   ", "No authorization code"),
    ],
)
def test_a4_extract_code_errors(pasted, message):
    with pytest.raises(WattsHomeAuthError, match=message):
        extract_code(pasted, "st")


async def test_a5_exchange_success(http):
    http.add("post", TOKEN_URL, {"json": {
        "access_token": "AT", "refresh_token": "RT", "expires_in": 3600, "id_token": make_jwt({"oid": "u1"}),
    }})
    tokens = await exchange_code(http.session, "CODE", "VERIFIER")
    sent = http.calls("post")[0][2]
    assert tokens.access_token == "AT" and tokens.refresh_token == "RT"
    assert tokens.expires_at > time.time() + 3500
    assert tokens.subject == "u1"
    assert sent["grant_type"] == "authorization_code" and sent["code_verifier"] == "VERIFIER"
    assert sent["redirect_uri"] == REDIRECT_URI and "client_secret" not in sent


async def test_a6_exchange_invalid_grant(http):
    http.add("post", TOKEN_URL, {"status": 400, "json": {"error": "invalid_grant", "error_description": "AADB2C90080: expired"}})
    with pytest.raises(WattsHomeAuthError, match="AADB2C90080"):
        await exchange_code(http.session, "CODE", "V")


async def test_a7_exchange_unreachable(http):
    http.add("post", TOKEN_URL, {"exc": aiohttp.ClientConnectionError("down")})
    with pytest.raises(WattsHomeConnectionError):
        await exchange_code(http.session, "CODE", "V")


async def test_a8_refresh_only_when_stale(http):
    http.add("post", TOKEN_URL, {"json": {"access_token": "NEW", "refresh_token": "RT2", "expires_in": 3600}})
    fresh = TokenManager(http.session, TokenSet("OLD", "RT", time.time() + 3600))
    assert await fresh.async_get_access_token() == "OLD"
    stale = TokenManager(http.session, TokenSet("OLD", "RT", time.time() + 60))
    assert await stale.async_get_access_token() == "NEW"
    assert len(http.calls("post")) == 1
    assert http.calls("post")[0][2]["grant_type"] == "refresh_token"


async def test_a9_refresh_keeps_missing_fields_and_notifies(http):
    seen: list[TokenSet] = []
    http.add("post", TOKEN_URL, {"json": {"access_token": "NEW", "expires_in": 3600}})
    mgr = TokenManager(http.session, TokenSet("OLD", "RT", 0, id_token="ID"), seen.append)
    await mgr.async_refresh()
    assert mgr.tokens.access_token == "NEW"
    assert mgr.tokens.refresh_token == "RT" and mgr.tokens.id_token == "ID"
    assert seen == [mgr.tokens]


async def test_a9_async_callback_awaited(http):
    seen = []

    async def cb(t):
        seen.append(t)

    http.add("post", TOKEN_URL, {"json": {"access_token": "NEW", "refresh_token": "RT2", "expires_in": 60}})
    await TokenManager(http.session, TokenSet("OLD", "RT", 0), cb).async_refresh()
    assert len(seen) == 1


async def test_a9_refresh_without_refresh_token():
    with pytest.raises(WattsHomeAuthError):
        await TokenManager(None, TokenSet("OLD", "", 0)).async_refresh()


def test_a10_tokenset_roundtrip_and_subject():
    t = TokenSet("a", "r", 123.0, id_token=make_jwt({"sub": "s1"}))
    assert TokenSet.from_dict(t.as_dict()) == t
    assert t.subject == "s1"
    assert TokenSet("not-a-jwt", "r", 0).subject is None


# Temporary sign-in-service failures must not force a new sign-in (TESTING.md A11–A13) ----
async def test_a11_token_endpoint_outage_is_connection_error(http):
    http.add("post", TOKEN_URL, {"status": 503, "text": "<html>Service Unavailable</html>"})
    manager = TokenManager(http.session, TokenSet("OLD", "RT", time.time() - 10))
    with pytest.raises(WattsHomeConnectionError):
        await manager.async_get_access_token()
    assert manager.tokens.refresh_token == "RT"


async def test_a12_token_endpoint_429_is_rate_limit(http):
    http.add("post", TOKEN_URL, {"status": 429, "text": "", "headers": {"Retry-After": "60"}})
    with pytest.raises(WattsHomeRateLimitError) as err:
        await exchange_code(http.session, "CODE", "V")
    assert err.value.retry_after == 60


async def test_a13_non_json_rejection_is_auth_error_and_sends_user_agent(http):
    http.add("post", TOKEN_URL, {"status": 400, "text": "<html>Bad Request</html>"})
    with pytest.raises(WattsHomeAuthError, match="HTTP 400"):
        await exchange_code(http.session, "CODE", "V")
    assert http.calls("post")[0][3]["User-Agent"] == USER_AGENT
