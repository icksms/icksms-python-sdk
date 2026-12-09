"""Print the cheapest tiers with stock, then exit.

Run:  ICKSMS_API_KEY=... python examples/stock_snapshot.py
"""

from icksms import IcksmsClient


def main() -> None:
    with IcksmsClient() as client:
        balance = client.balance()
        rows = client.stock().get("items") or []
        rows = [r for r in rows if int(r.get("total") or 0) > 0]
        rows.sort(key=lambda r: float(r.get("unit_price") or 0))
        print(f"balance: {balance:.3f} USDT")
        print(f"tiers in stock: {len(rows)}\n")
        for row in rows[:15]:
            print(
                f"{row['item_key']:<16} {row.get('name', '')[:34]:<34} "
                f"{float(row.get('unit_price') or 0):>7.3f} USDT  stock {int(row.get('total') or 0):>6}"
            )


if __name__ == "__main__":
    main()
