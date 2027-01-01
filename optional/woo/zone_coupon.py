"""Check whether a coupon reduces the delivered total in an isolated two-zone shop."""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .zones import COUNTRIES, PRICES, STEPS
from .zones import REPORT as SOURCE

REPORT = SOURCE.with_name("woo-zone-coupon.json")
COUPONS = {"none": ("", 0), "save10": ("save10", 10000), "one": ("one", 1)}


def read(ask, product, country, name):
    address = {
        "KR": {"postcode": "04524"},
        "JP": {"country": "JP", "state": "JP13", "postcode": "1000001"},
    }[country]
    return ask("rest", id=product, coupon=COUPONS[name][0], **address)


def check(cart, amount, terms, name):
    discount = COUPONS[name][1]
    subtotal = amount - discount
    basis = amount if terms["before_coupon"] else subtotal
    fee = 0 if basis >= terms["minimum"] else terms["fee"]
    if cart != {
        "status": "ready",
        "sku": "UTC",
        "currency": "KRW",
        "decimals": 0,
        "count": 1,
        "coupon_applied": bool(discount),
        "shipping": fee,
        "discount": discount,
        "tax": 0,
        "total": subtotal + fee,
    }:
        raise ValueError("Unexpected fresh checkout")


def summarize(rows):
    result = {}
    for name in ("save10", "one"):
        changes = Counter()
        for row in rows:
            for carts in row["carts"].values():
                if name in carts:
                    difference = carts[name]["total"] - carts["none"]["total"]
                    changes[str(difference)] += 1
        result[name] = dict(changes)
    return result


def run():
    from .runtime import store

    baseline = json.loads(SOURCE.read_bytes())["observations"]
    rows = []
    with store() as ask, ThreadPoolExecutor(2) as pool:
        product = ask(
            "seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=False
        )["ids"]["UTC"]
        ask("zones", op="setup")
        flags = dict.fromkeys(COUNTRIES, False)
        for amount in PRICES:
            ask("update", id=product, price=amount)
            for country in STEPS:
                if country:
                    flags[country] = not flags[country]
                    ask(
                        "zones", op="set", country=country, before_coupon=flags[country]
                    )
                source = baseline[len(rows)]
                public = ask("zones", op="read", id=product)
                if public != source["public"] or public["price"] != amount:
                    raise ValueError("Different public terms")
                names = (
                    ("none", "save10", "one")
                    if amount == 100000
                    else ("none", "save10")
                )
                calls = {
                    c: {k: pool.submit(read, ask, product, c, k) for k in names}
                    for c in COUNTRIES
                }
                carts = {}
                for c, futures in calls.items():
                    carts[c] = {k: v.result() for k, v in futures.items()}
                    for name, cart in carts[c].items():
                        check(cart, amount, public["zones"][c], name)
                    if carts[c]["save10"] != source["carts"][c]:
                        raise ValueError("Coupon checkout changed")
                if ask("zones", op="read", id=product) != public:
                    raise ValueError("Shipping rule changed during checkout")
                rows.append({"public": public, "carts": carts})
            print(amount, summarize(rows), flush=True)
        orders = ask("orders")["count"]
        if orders or len(rows) != len(baseline):
            raise ValueError("Unexpected orders or missing observations")
        return {
            "versions": ask("versions"),
            "orders": orders,
            "observations": rows,
            "delta_krw": summarize(rows),
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    report = run()
    if args.save:
        REPORT.write_text(
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
