"""Exception types raised by the icksms client."""

from __future__ import annotations


class IcksmsError(Exception):
    """Base class for every error raised by this package."""


class ApiError(IcksmsError):
    """The API returned an error response (4xx/5xx or ``ok: false``)."""


class AuthError(IcksmsError):
    """Missing or rejected API key."""


class InsufficientBalance(IcksmsError):
    """HTTP 402: the account balance is too low for the request."""


class RateLimited(IcksmsError):
    """HTTP 429: too many requests from this IP."""


class Timeout(IcksmsError):
    """The request timed out after all retries."""
