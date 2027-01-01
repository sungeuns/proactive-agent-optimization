"""Independent guest-cart checks around a shipping threshold in two synthetic zones."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPORT = Path(__file__).resolve().parents[2] / "results/woo-zones.json"
COUNTRIES = ("KR", "JP")
# Each row changes just one rule, with no change to the product or the other rule.
STEPS = (None, "JP", "KR", "JP", "KR")
PRICES = (99999, 100000, 100001, 109999, 110000, 110001)


def guest(ask, product, country):
    if country not in COUNTRIES:
        raise ValueError("Unexpected test zone")
    address = (
        {"postcode": "04524"}
        if country == "KR"
        else {
            "country": "JP",
            "state": "JP13",
            "postcode": "1000001",
        }
    )
    return ask("rest", id=product, coupon="save10", **address)


def snapshot(ask, product, amount, flags, pool):
    observed = ask("zones", op="read", id=product)
    if observed != {
        "sku": "UTC",
        "stock": True,
        "price": amount,
        "zones": {
            c: {"minimum": 100000, "fee": 15000, "before_coupon": flags[c]}
            for c in COUNTRIES
        },
    }:
        raise ValueError("Unexpected settings or product")
    pending = {c: pool.submit(guest, ask, product, c) for c in COUNTRIES}
    carts = {c: task.result() for c, task in pending.items()}
    for country, cart in carts.items():
        fee = 15000 if amount < (100000 if flags[country] else 110000) else 0
        if cart != {
            "status": "ready",
            "sku": "UTC",
            "currency": "KRW",
            "decimals": 0,
            "count": 1,
            "coupon_applied": True,
            "discount": 10000,
            "tax": 0,
            "shipping": fee,
            "total": amount + fee - 10000,
        }:
            raise ValueError("Unexpected guest checkout")
    if ask("zones", op="read", id=product) != observed:
        raise ValueError("Unstable settings during guest checkout")
    return {"public": observed, "carts": carts}


def run():
    from .runtime import store

    with store() as ask, ThreadPoolExecutor(2) as pool:
        product = ask(
            "seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=False
        )["ids"]["UTC"]
        ask("zones", op="setup")
        flags = dict.fromkeys(COUNTRIES, False)
        initial = snapshot(ask, product, 150000, flags, pool)
        records = []
        for amount in PRICES:
            ask("update", id=product, price=amount)
            for country in STEPS:
                if country:
                    flags[country] = not flags[country]
                    ask(
                        "zones", op="set", country=country, before_coupon=flags[country]
                    )
                records.append(snapshot(ask, product, amount, flags, pool))
            print(amount, "checked both guest carts for 5 settings", flush=True)
        ask("update", id=product, stock=False)
        sold = ask("zones", op="read", id=product)
        if sold["stock"] is not False:
            raise ValueError("Out-of-stock product reported available")
        orders = ask("orders")["count"]
        if orders:
            raise ValueError("Unexpected order")
        return {
            "versions": ask("versions"),
            "initial": initial,
            "observations": records,
            "unavailable": sold,
            "orders": orders,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    report = run()
    if args.save:
        REPORT.write_text(
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
