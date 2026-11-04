"""Azure AD B2C sign-in for Watts Home (authorization code + PKCE, public client).

The Watts app's registered redirect URI uses a custom scheme (msal<client-id>://auth), so a
browser cannot hand the code back automatically. The user signs in, then copies the final
address the browser tried to open (it contains ?code=...). ``extract_code`` accepts that
address or the bare code.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp

from .const import AUTHORIZE_URL, CLIENT_ID, REDIRECT_URI, SCOPES, TOKEN_URL, USER_AGENT
from .exceptions import WattsHomeAuthError, WattsHomeConnectionError, WattsHomeRateLimitError
from .retry import parse_retry_after

# Refresh this many seconds before the access token expires.
_EXPIRY_MARGIN = 120


def generate_pkce() -> tuple[str, str]:
    """Return a PKCE (verifier, S256 challenge) pair."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url(code_challenge: str, state: str) -> str:
    """Build the sign-in URL to open in a browser."""
    params = {
        "client_id": CLIENT_ID,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "response_mode": "query",
        "scope": " ".join(SCOPES),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "prompt": "login",
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def extract_code(redirect_url_or_code: str, expected_state: str | None = None) -> str:
    """Pull the authorization code from the pasted redirect address, or accept a bare code."""
    value = redirect_url_or_code.strip()
    # Accept a whole pasted log line, e.g. Chrome's "Failed to launch 'msal…://auth/?…' because …".
    match = re.search(r"msal[0-9a-f-]+://auth[^\s'\"]*", value)
    if match:
        value = match.group(0)
    looks_like_url = bool(match) or "://" in value or "?" in value or "=" in value
    if not looks_like_url:
        if not value:
            raise WattsHomeAuthError("No authorization code was provided.")
        return value
    query = parse_qs(urlparse(value).query) or parse_qs(value.split("?", 1)[-1])
    if "error" in query:
        desc = query.get("error_description", [""])[0]
        raise WattsHomeAuthError(f"Sign-in failed: {query['error'][0]} {desc}".strip())
    if expected_state is not None and query.get("state", [None])[0] != expected_state:
        raise WattsHomeAuthError("The pasted address is from a different sign-in attempt. Start again.")
    code = query.get("code", [None])[0]
    if not code:
        raise WattsHomeAuthError("No authorization code was found in the pasted address.")
    return code


def decode_jwt_claims(token: str) -> dict[str, Any]:
    """Decode a JWT payload WITHOUT verifying it. Use only to read identifiers from our own tokens."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError):
        return {}


@dataclass
class TokenSet:
    """Serializable token state."""

    access_token: str
    refresh_token: str
    expires_at: float
    id_token: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TokenSet:
        return cls(
            access_token=data["access_token"],
            refresh_token=data["refresh_token"],
            expires_at=float(data["expires_at"]),
            id_token=data.get("id_token"),
        )

    @property
    def subject(self) -> str | None:
        """Stable user identifier (the B2C object ID) from the tokens."""
        for tok in (self.id_token, self.access_token):
            if tok:
                claims = decode_jwt_claims(tok)
                if claims.get("oid") or claims.get("sub"):
                    return claims.get("oid") or claims.get("sub")
        return None


TokenCallback = Callable[[TokenSet], Awaitable[None] | None]


async def _token_request(session: aiohttp.ClientSession, form: dict[str, str]) -> TokenSet:
    try:
        async with session.post(TOKEN_URL, data=form, headers={"User-Agent": USER_AGENT}) as resp:
            status = resp.status
            retry_after_header = resp.headers.get("Retry-After")
            text = await resp.text()
    except (aiohttp.ClientError, TimeoutError) as err:
        raise WattsHomeConnectionError(f"Could not reach the Watts sign-in service: {err}") from err
    # Throttling and outages are temporary: don't treat them as a rejected sign-in.
    if status == 429:
        raise WattsHomeRateLimitError(
            "The Watts sign-in service rate limited the request (HTTP 429)",
            retry_after=parse_retry_after(retry_after_header),
        )
    if status >= 500:
        raise WattsHomeConnectionError(f"The Watts sign-in service returned HTTP {status}")
    try:
        body = json.loads(text) if text else {}
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    if status != 200 or "access_token" not in body:
        desc = body.get("error_description") or body.get("error") or f"HTTP {status}"
        raise WattsHomeAuthError(f"Token request failed: {desc}")
    return TokenSet(
        access_token=body["access_token"],
        refresh_token=body.get("refresh_token") or form.get("refresh_token", ""),
        expires_at=time.time() + int(body.get("expires_in", 3600)),
        id_token=body.get("id_token"),
    )


async def exchange_code(session: aiohttp.ClientSession, code: str, code_verifier: str) -> TokenSet:
    """Exchange an authorization code for tokens."""
    return await _token_request(
        session,
        {
            "client_id": CLIENT_ID,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": code_verifier,
            "scope": " ".join(SCOPES),
        },
    )


class TokenManager:
    """Holds tokens, refreshes them when needed, and reports new tokens so the caller can persist them."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        tokens: TokenSet,
        on_update: TokenCallback | None = None,
    ) -> None:
        self._session = session
        self.tokens = tokens
        self._on_update = on_update

    async def async_get_access_token(self) -> str:
        if time.time() >= self.tokens.expires_at - _EXPIRY_MARGIN:
            await self.async_refresh()
        return self.tokens.access_token

    async def async_refresh(self) -> None:
        if not self.tokens.refresh_token:
            raise WattsHomeAuthError("No refresh token is stored. Sign in again.")
        new = await _token_request(
            self._session,
            {
                "client_id": CLIENT_ID,
                "grant_type": "refresh_token",
                "refresh_token": self.tokens.refresh_token,
                "scope": " ".join(SCOPES),
            },
        )
        if not new.id_token:
            new.id_token = self.tokens.id_token
        self.tokens = new
        if self._on_update:
            result = self._on_update(new)
            if result is not None:
                await result
