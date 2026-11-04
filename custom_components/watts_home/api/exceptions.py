"""Exceptions raised by the Watts Home API client."""


class WattsHomeError(Exception):
    """Base error for the Watts Home client."""


class WattsHomeAuthError(WattsHomeError):
    """Authentication failed or the refresh token is no longer valid. The user must sign in again."""


class WattsHomeApiError(WattsHomeError):
    """The API returned an error status or a non-zero errorNumber."""

    def __init__(self, message: str, status: int | None = None, error_number: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.error_number = error_number
        self.retry_after: float | None = None


class WattsHomeRateLimitError(WattsHomeApiError):
    """The API asked us to slow down (HTTP 429). ``retry_after`` is in seconds when the server gave one."""

    def __init__(self, message: str, status: int | None = 429, retry_after: float | None = None) -> None:
        super().__init__(message, status=status)
        self.retry_after = retry_after


class WattsHomeConnectionError(WattsHomeError):
    """The API could not be reached."""
