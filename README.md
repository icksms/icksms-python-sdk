# icksms-python-sdk

Python client for the [icksms](https://icksms.com/) SMS verification API: check stock,
buy US physical-SIM numbers, poll for the verification code, renew numbers, and
query IP proxy inventory.

The API rents **US T-Mobile physical SIM** lines (non-VoIP) for SMS verification —
useful for testing signup flows, QA automation, and integrations that need a real
carrier number rather than a virtual one.

## Install

```bash
pip install icksms
```

Or from source:

```bash
git clone https://github.com/shayuyy1313/icksms-python-sdk.git
cd icksms-python-sdk
pip install -e .
```

## Authentication

Every request sends the `X-Api-Key` header. Keep the key out of your code:

```bash
export ICKSMS_API_KEY="your-key"
```

Get a key from the API page of your icksms account (docs:
<https://icksms.com/apidoc2.html>).

## Quick start

```python
from icksms import IcksmsClient

with IcksmsClient() as client:
    print("balance:", client.balance(), "USDT")

    # 1. find a tier: every row is an item_key you can buy
    for row in client.stock()["items"][:5]:
        print(row["item_key"], row["name"], row["unit_price"], "stock:", row["total"])

    # 2. buy one number and wait for the code
    result = client.buy_and_wait(row["item_key"], timeout=180)
    print("number:", result["number"])
    print("code payload:", result["code"])
```

## What you can do

| Method | Endpoint | Purpose |
|---|---|---|
| `market()` | `GET /api/v1/projects/market` | projects on sale |
| `stock(item_key=None)` | `GET /api/open/stock` | tiers, price, stock |
| `balance()` | via stock | account balance (USDT) |
| `prefix_options(item_key)` | `GET /api/v1/numbers/prefix-options` | available prefixes |
| `success_stats(item_key)` | `GET /api/open/sms-stats` | per-prefix delivery rate |
| `buy(...)` | `POST /api/open/buy` | buy numbers (idempotent) |
| `orders()` | `GET /api/open/orders` | order history |
| `numbers()` | `GET /api/open/numbers` | numbers you own |
| `link(number)` | `GET /api/open/link` | SMS link for a number |
| `code(number, wait=60)` | `GET /api/open/code` | latest code (long-poll) |
| `sms(number)` | `GET /api/open/sms` | all SMS for a number |
| `sms_recent(limit)` | `GET /api/v1/sms/recent` | recent SMS across numbers |
| `sms_cursor(...)` | `GET /api/v1/sms/cursor` | paginated SMS search |
| `wait_for_code(number)` | wraps `code` | poll until a code arrives |
| `renew(numbers)` | `POST /api/open/renew` | extend numbers |
| `ip_stock()` / `ip_buy()` | `/api/open/ip/*` | IP proxy inventory |

## Buying safely

Two fields matter in production:

- **`client_request_id`** — makes a retry return the *same* order for 180 seconds
  instead of charging twice. The client generates one automatically; pass your own
  if your job may be re-run.
- **`min_quantity`** — the order fails and refunds if the system cannot allocate at
  least that many numbers. Without it you may receive fewer numbers than requested.

```python
order = client.buy(
    item_key="c1p11t1499",
    quantity=5,
    min_quantity=3,
    prefixes=["1603"],
    client_request_id="job-2026-12-09-001",
)
```

## Example: retry-safe job

```python
from icksms import IcksmsClient, ApiError

with IcksmsClient() as client:
    order = client.buy("c1p11t1499", quantity=1, client_request_id="job-001")
    number = order["numbers"][0]["number"]
    payload = client.wait_for_code(number, timeout=240)
    if not payload.get("code"):
        # No code: the number may be expired or the platform rejected it.
        # Check account status, then try another tier/number.
        print("no code yet:", payload)
```

## Error handling

```python
from icksms import AuthError, ApiError, InsufficientBalance, RateLimited

try:
    client.buy("c1p11t1499")
except AuthError:
    ...        # key missing or rejected
except InsufficientBalance:
    ...        # HTTP 402, top up
except RateLimited:
    ...        # 429, back off (limits: 20 req/s per IP)
except ApiError as exc:
    ...        # any other API error, exc contains the detail
```

## Notes

- Amounts are USDT. Billing happens only when numbers are successfully allocated.
- Rate limits: 20 req/s per IP (burst 40), 20 concurrent connections.
- Codes can be polled cheaply with `wait=60` (long polling) instead of a tight loop.
- This SDK covers the customer API. Do not use it to bypass a platform's terms of
  service — a real number makes verification *possible*, not automatically allowed.

## License

MIT
