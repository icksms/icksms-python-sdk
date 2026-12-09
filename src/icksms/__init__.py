"""icksms — Python client for the icksms SMS verification API.

Quick start::

    from icksms import IcksmsClient

    with IcksmsClient() as client:          # reads ICKSMS_API_KEY
        stock = client.stock()
        tier = stock["items"][0]["item_key"]
        result = client.buy_and_wait(tier)
        print(result["order"]["numbers"], result["code"])
"""

from .client import DEFAULT_BASE_URL, IcksmsClient, iter_pages, new_request_id
from .exceptions import (
    ApiError,
    AuthError,
    IcksmsError,
    InsufficientBalance,
    RateLimited,
    Timeout,
)

__all__ = [
    "IcksmsClient",
    "DEFAULT_BASE_URL",
    "iter_pages",
    "new_request_id",
    "IcksmsError",
    "ApiError",
    "AuthError",
    "InsufficientBalance",
    "RateLimited",
    "Timeout",
]

__version__ = "0.1.0"
