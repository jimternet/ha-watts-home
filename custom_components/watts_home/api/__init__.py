"""Watts Home cloud API client.

Kept free of Home Assistant imports so it can later be published as a standalone library.
"""

from .auth import TokenManager, TokenSet, build_authorize_url, exchange_code, extract_code, generate_pkce
from .client import WattsHomeClient
from .exceptions import (
    WattsHomeApiError,
    WattsHomeAuthError,
    WattsHomeConnectionError,
    WattsHomeError,
    WattsHomeRateLimitError,
)
from .models import WattsDevice, WattsLocation

__all__ = [
    "TokenManager",
    "TokenSet",
    "WattsDevice",
    "WattsHomeApiError",
    "WattsHomeAuthError",
    "WattsHomeClient",
    "WattsHomeConnectionError",
    "WattsHomeError",
    "WattsHomeRateLimitError",
    "WattsLocation",
    "build_authorize_url",
    "exchange_code",
    "extract_code",
    "generate_pkce",
]
