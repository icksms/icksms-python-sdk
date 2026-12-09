"""icksms API client (Python).

A small, dependency-light client for the icksms SMS verification API:
stock lookup, number purchase, SMS polling, renewal, and IP proxy endpoints.

Auth: every request sends the ``X-Api-Key`` header. Keep the key in an
environment variable; never commit it.

Docs: https://icksms.com/apidoc2.html
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Any, Iterable, Iterator

import httpx

from .exceptions import (
    ApiError,
    AuthError,
    InsufficientBalance,
    RateLimited,
    Timeout,
)

DEFAULT_BASE_URL = "https://icksms.com"

# Localhost is allowed over plain HTTP for local testing/mocks only.
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


def _check_base_url(base_url: str) -> str:
    """Validate ``base_url``.

    The API key travels in the ``X-Api-Key`` request header, so plain HTTP would
    expose it in transit. Only HTTPS is accepted (localhost may use HTTP).
    """
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return DEFAULT_BASE_URL
    low = url.lower()
    if low.startswith("https://"):
        return url
    if low.startswith("http://"):
        host_part = low[len("http://"):].split("/")[0]
        host = host_part.rsplit(":", 1)[0] if host_part.count(":") == 1 else host_part
        if host in _LOCAL_HOSTS:
            return url
        raise ValueError(
            "base_url must use https:// — the API key is sent in a request "
            "header, so plain HTTP would expose it. Use https://icksms.com."
        )
    raise ValueError(
        "base_url must be an absolute URL such as https://icksms.com."
    )


class IcksmsClient:
    """Thin wrapper over the icksms HTTP API.

    Parameters
    ----------
    api_key:
        Customer API key. Defaults to the ``ICKSMS_API_KEY`` environment variable.
    base_url:
        API host, defaults to ``https://icksms.com``.
    timeout:
        Per-request timeout in seconds.
    max_retries:
        Retries for 429/5xx and network errors (exponential backoff).
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        key = api_key or os.environ.get("ICKSMS_API_KEY", "")
        if not key:
            raise AuthError(
                "Missing API key: pass api_key=... or set ICKSMS_API_KEY. "
                "Get a key at https://icksms.com (API docs page)."
            )
        self._api_key = key
        self._base_url = _check_base_url(base_url)
        self._timeout = timeout
        self._max_retries = max_retries
        # follow_redirects=False: the API never redirects, and httpx forwards
        # custom headers (including X-Api-Key) across hosts on redirect — a
        # redirect would leak the key to whatever host it points at.
        self._client = httpx.Client(
            base_url=self._base_url,
            timeout=timeout,
            headers={"X-Api-Key": key, "Accept": "application/json"},
            follow_redirects=False,
        )

    # ---------------------------------------------------------------- plumbing
    def __enter__(self) -> "IcksmsClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        attempt = 0
        while True:
            attempt += 1
            try:
                response = self._client.request(
                    method, path, params=_clean(params), json=json_body
                )
            except httpx.TimeoutException as exc:  # network timeout
                if attempt > self._max_retries:
                    raise Timeout(f"Request timed out: {method} {path}") from exc
                time.sleep(2 ** (attempt - 1))
                continue
            except httpx.HTTPError as exc:
                if attempt > self._max_retries:
                    raise ApiError(f"Network error: {exc}") from exc
                time.sleep(2 ** (attempt - 1))
                continue

            if response.status_code == 429:
                if attempt > self._max_retries:
                    raise RateLimited("Rate limited (20 req/s per IP, 20 concurrent).")
                time.sleep(2 ** (attempt - 1))
                continue

            if response.status_code >= 500:
                if attempt > self._max_retries:
                    raise ApiError(
                        f"Server error {response.status_code}: {response.text[:200]}"
                    )
                time.sleep(2 ** (attempt - 1))
                continue

            if 300 <= response.status_code < 400:
                # follow_redirects=False above; the API is not expected to redirect.
                # Refuse instead of following, so X-Api-Key is never forwarded to
                # whatever host the redirect points at.
                raise ApiError(
                    f"Unexpected redirect ({response.status_code}) from {method} {path}; "
                    "not followed so the API key is not forwarded to another host."
                )

            return _handle(response)

    # ------------------------------------------------------------------ market
    def market(self, country: str | None = None) -> list[dict[str, Any]]:
        """List projects currently on sale: ``GET /api/v1/projects/market``."""
        data = self._request("GET", "/api/v1/projects/market", params={"country": country})
        return data.get("items") or data.get("projects") or []

    def stock(
        self, item_key: str | None = None, with_prefixes: bool = False
    ) -> dict[str, Any]:
        """Stock and price rows: ``GET /api/open/stock``.

        Each row is a tier; pass ``row["item_key"]`` to :meth:`buy`.
        """
        params: dict[str, Any] = {"item_key": item_key}
        if with_prefixes:
            params["with_prefixes"] = 1
        return self._request("GET", "/api/open/stock", params=params)

    def balance(self) -> float:
        """Account balance in USDT."""
        return float(self.stock().get("balance_usdt") or 0)

    def prefix_options(self, item_key: str) -> dict[str, Any]:
        """Available prefixes for a tier: ``GET /api/v1/numbers/prefix-options``."""
        return self._request(
            "GET", "/api/v1/numbers/prefix-options", params={"item_key": item_key}
        )

    def success_stats(self, item_key: str | None = None) -> dict[str, Any]:
        """Per-prefix delivery stats: ``GET /api/open/sms-stats``.

        ``rate`` is 0.83 for 83%; ``null`` when the sample is too small.
        """
        return self._request("GET", "/api/open/sms-stats", params={"item_key": item_key})

    # -------------------------------------------------------------------- buy
    def buy(
        self,
        item_key: str,
        quantity: int = 1,
        *,
        prefixes: Iterable[str] | None = None,
        strict_prefixes: bool | None = None,
        min_quantity: int | None = None,
        client_request_id: str | None = None,
        customer: str | None = None,
    ) -> dict[str, Any]:
        """Buy numbers: ``POST /api/open/buy``.

        ``client_request_id`` makes retries idempotent for 180 seconds — always
        send one for production use. ``customer`` is the downstream identifier
        for reseller accounts.
        """
        body: dict[str, Any] = {
            "item_key": item_key,
            "quantity": int(quantity),
            "client_request_id": client_request_id or new_request_id(),
        }
        if prefixes:
            body["prefixes"] = list(prefixes)
        if strict_prefixes is not None:
            body["strict_prefixes"] = bool(strict_prefixes)
        if min_quantity is not None:
            body["min_quantity"] = int(min_quantity)
        if customer:
            body["customer"] = customer
        return self._request("POST", "/api/open/buy", json_body=body)

    # -------------------------------------------------------- orders / numbers
    def orders(
        self,
        *,
        customer: str | None = None,
        limit: int = 50,
        page: int | None = None,
        page_size: int | None = None,
    ) -> dict[str, Any]:
        """Orders: ``GET /api/open/orders``."""
        params: dict[str, Any] = {"customer": customer, "limit": limit}
        if page is not None:
            params["page"] = page
        if page_size is not None:
            params["page_size"] = page_size
        return self._request("GET", "/api/open/orders", params=params)

    def numbers(
        self,
        *,
        days: int | None = None,
        item_key: str | None = None,
        q: str | None = None,
        include_expired: bool = False,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Numbers you own: ``GET /api/open/numbers``."""
        params: dict[str, Any] = {
            "days": days,
            "item_key": item_key,
            "q": q,
            "include_expired": 1 if include_expired else None,
            "limit": limit,
        }
        data = self._request("GET", "/api/open/numbers", params=params)
        return data.get("items") or []

    def link(self, number: str, item_key: str | None = None) -> dict[str, Any]:
        """SMS link for one number: ``GET /api/open/link``."""
        return self._request(
            "GET", "/api/open/link", params={"number": number, "item_key": item_key}
        )

    # -------------------------------------------------------------------- sms
    def code(
        self, number: str = "", order_id: int = 0, wait: int = 0
    ) -> dict[str, Any]:
        """Latest verification code: ``GET /api/open/code``.

        ``wait`` enables long polling (seconds), e.g. ``wait=60`` — cheaper than
        hammering the endpoint in a loop.
        """
        return self._request(
            "GET", "/api/open/code", params={"number": number, "order_id": order_id, "wait": wait}
        )

    def sms(self, number: str) -> dict[str, Any]:
        """All SMS for one number: ``GET /api/open/sms``."""
        return self._request("GET", "/api/open/sms", params={"number": number})

    def sms_recent(self, limit: int = 10) -> dict[str, Any]:
        """Recent SMS across your numbers: ``GET /api/v1/sms/recent``."""
        return self._request("GET", "/api/v1/sms/recent", params={"limit": int(limit)})

    def sms_by_token(self, token: str) -> dict[str, Any]:
        """Public SMS lookup by link token: ``GET /api/v1/sms/token``."""
        return self._request("GET", "/api/v1/sms/token", params={"token": token})

    def sms_cursor(
        self,
        *,
        keyword: str | None = None,
        country: str | None = None,
        item_key: str | None = None,
        number: str | None = None,
        cursor: int = 0,
        page_size: int = 25,
        time_start: str | None = None,
    ) -> dict[str, Any]:
        """Cursor-paginated SMS search: ``GET /api/v1/sms/cursor``."""
        return self._request(
            "GET",
            "/api/v1/sms/cursor",
            params={
                "keyword": keyword,
                "country": country,
                "item_key": item_key,
                "number": number,
                "cursor": int(cursor),
                "page_size": int(page_size),
                "time_start": time_start,
            },
        )

    def wait_for_code(
        self,
        number: str,
        *,
        timeout: float = 180.0,
        interval: float = 5.0,
        max_wait_param: int = 60,
    ) -> dict[str, Any]:
        """Poll until a code arrives or ``timeout`` is reached.

        Uses the endpoint's own long-poll parameter (``wait``) so the loop makes
        at most ``timeout / max_wait_param`` requests.
        """
        deadline = time.monotonic() + timeout
        last: dict[str, Any] = {}
        while time.monotonic() < deadline:
            remaining = int(min(max_wait_param, max(1, deadline - time.monotonic())))
            last = self.code(number=number, wait=remaining)
            if _has_code(last):
                return last
            time.sleep(min(interval, max(0.0, deadline - time.monotonic())))
        return last

    def buy_and_wait(
        self,
        item_key: str,
        *,
        quantity: int = 1,
        prefixes: Iterable[str] | None = None,
        timeout: float = 180.0,
        **buy_kwargs: Any,
    ) -> dict[str, Any]:
        """Convenience: buy one number and return it together with its code."""
        order = self.buy(item_key, quantity, prefixes=prefixes, **buy_kwargs)
        numbers = order.get("numbers") or []
        if not numbers:
            return {"order": order, "number": None, "code": None}
        number = numbers[0]["number"]
        code = self.wait_for_code(number, timeout=timeout)
        return {"order": order, "number": number, "code": code}

    # ----------------------------------------------------------------- renew
    def renew(
        self,
        numbers: Iterable[str],
        *,
        client_request_id: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Renew numbers: ``POST /api/open/renew`` (up to 200 per request)."""
        body: dict[str, Any] = {
            "numbers": list(numbers),
            "client_request_id": client_request_id or new_request_id("renew"),
        }
        if note:
            body["note"] = note
        return self._request("POST", "/api/open/renew", json_body=body)

    def renew_requests(self, limit: int = 50) -> dict[str, Any]:
        """Renewal requests: ``GET /api/open/renew/requests``."""
        return self._request("GET", "/api/open/renew/requests", params={"limit": limit})

    # -------------------------------------------------------------------- ip
    def ip_stock(self) -> dict[str, Any]:
        """IP proxy stock: ``GET /api/open/ip/stock``."""
        return self._request("GET", "/api/open/ip/stock")

    def ip_buy(self, **body: Any) -> dict[str, Any]:
        """Buy IP proxies: ``POST /api/open/ip/buy``.

        Field names follow the web API; see the docs page for the exact payload.
        """
        return self._request("POST", "/api/open/ip/buy", json_body=body)

    def ip_orders(self, **params: Any) -> dict[str, Any]:
        return self._request("GET", "/api/open/ip/orders", params=params)

    def ip_order(self, order_id: int) -> dict[str, Any]:
        return self._request("GET", "/api/open/ip/order", params={"order_id": order_id})

    def ip_renew(self, order_id: int, **body: Any) -> dict[str, Any]:
        payload = {"order_id": order_id, **body}
        return self._request("POST", "/api/open/ip/renew", json_body=payload)


# ------------------------------------------------------------------- helpers
def new_request_id(prefix: str = "req") -> str:
    """Idempotency key: 8-64 chars of letters, digits, ``. _ : -``."""
    return f"{prefix}-{uuid.uuid4().hex[:20]}"


def _clean(params: dict[str, Any] | None) -> dict[str, Any] | None:
    if not params:
        return None
    return {k: v for k, v in params.items() if v is not None and v != ""}


def _handle(response: httpx.Response) -> dict[str, Any]:
    if response.status_code in (401, 403):
        raise AuthError(f"Auth failed ({response.status_code}): {_detail(response)}")
    if response.status_code == 402:
        raise InsufficientBalance(f"Insufficient balance: {_detail(response)}")
    if response.status_code >= 400:
        raise ApiError(f"HTTP {response.status_code}: {_detail(response)}")
    try:
        data = response.json()
    except ValueError as exc:
        raise ApiError(f"Non-JSON response: {response.text[:200]}") from exc
    if isinstance(data, dict) and data.get("ok") is False:
        raise ApiError(str(data.get("detail") or data))
    return data


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict):
        return str(body.get("detail") or body)[:300]
    return str(body)[:300]


def _has_code(payload: dict[str, Any]) -> bool:
    """Best-effort detection of a delivered code in ``/api/open/code`` output."""
    if not isinstance(payload, dict):
        return False
    for key in ("code", "sms_code", "verification_code"):
        value = payload.get(key)
        if value:
            return True
    text = str(payload.get("content") or payload.get("text") or "")
    import re

    return bool(re.search(r"\b\d{4,8}\b", text))


def iter_pages(
    fetch: Any, *, start: int = 0, page_size: int = 25, limit: int = 500
) -> Iterator[dict[str, Any]]:
    """Iterate ``/api/v1/sms/cursor`` pages until exhausted or ``limit``."""
    cursor = start
    seen = 0
    while seen < limit:
        page = fetch(cursor=cursor, page_size=page_size)
        items = page.get("items") or []
        if not items:
            return
        for item in items:
            yield item
            seen += 1
            if seen >= limit:
                return
        next_cursor = page.get("next_cursor") or page.get("cursor")
        if next_cursor in (None, cursor):
            return
        cursor = int(next_cursor)
