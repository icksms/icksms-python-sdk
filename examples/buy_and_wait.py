"""Buy one number and wait for the verification code.

Run:  ICKSMS_API_KEY=... python examples/buy_and_wait.py c1p11t1499
"""

import sys

from icksms import ApiError, IcksmsClient


def main() -> None:
    item_key = sys.argv[1] if len(sys.argv) > 1 else ""
    with IcksmsClient() as client:
        if not item_key:
            row = next(
                (r for r in client.stock().get("items") or [] if int(r.get("total") or 0) > 0),
                None,
            )
            if not row:
                print("no tier in stock")
                return
            item_key = row["item_key"]
            print("using first tier with stock:", item_key, row.get("name"))

        try:
            # client_request_id makes this safe to retry
            order = client.buy(item_key, quantity=1, client_request_id="example-buy-001")
        except ApiError as exc:
            print("buy failed:", exc)
            return

        numbers = order.get("numbers") or []
        if not numbers:
            print("order accepted but no numbers returned:", order)
            return

        number = numbers[0]["number"]
        print(f"bought {number} (order {order.get('order_id')}), waiting for code...")
        payload = client.wait_for_code(number, timeout=240)
        print("sms payload:", payload)


if __name__ == "__main__":
    main()
