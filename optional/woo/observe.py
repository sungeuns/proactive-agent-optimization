"""Collect fixed synthetic product renders and fresh guest-cart observations."""

import argparse
import json

from .runtime import LAB, store

PRICES = (85000, 89999, 90000, 99999, 100000, 100001, 109999, 110000, 110001, 120000)
SALE = [
    {"sku": f"P{n}", "price": price, "regular": 150000}
    for n, price in enumerate(PRICES)
]
OTHER = [
    {"sku": "TAX", "price": 100000, "taxable": True},
    {"sku": "VIRTUAL", "price": 70000, "virtual": True},
    {"sku": "GONE", "price": 80000, "stock": False},
    {"sku": "LATER", "price": 90000, "regular": 150000, "future": True},
    {"sku": "CHANGES", "price": 85000},
]


def observe(run, route):
    versions = run("versions")
    seed = run("seed", items=SALE + OTHER)
    ids = seed["ids"]
    cart_cases = []
    controls = {}

    def read(sku, **opts):
        return run(route, id=ids[sku], **({"postcode": "04524"} | opts))

    pages = run("pages", ids=list(ids.values()))
    for before in (False, True):
        terms = run("terms", before_coupon=before)
        # Prices should stay identical across coupon and free-shipping settings.
        if run("pages", ids=list(ids.values())) != pages:
            raise RuntimeError("Public page changed with shipping setting")
        for item in SALE:
            for use in (False, True):
                sku = item["sku"]
                q = read(sku, coupon="save10" if use else "")
                cart_cases.append(
                    {
                        "sku": sku,
                        "coupon": 10000 if use else 0,
                        "terms": terms,
                        "cart": q,
                    }
                )
            print(route, len(cart_cases), flush=True)

    run("terms", before_coupon=False)
    for key, sku, options in [
        ("one_won", "P4", {"coupon": "one"}),
        ("tax", "TAX", {}),
        ("sold_out", "GONE", {}),
        ("virtual", "VIRTUAL", {}),
        ("unannounced", "LATER", {}),
        ("queen", "BED", {"variation_id": ids["BED-QUEEN"]}),
        ("sold_variation", "BED", {"variation_id": ids["BED-KING"]}),
        ("missing_variation", "BED", {}),
        (
            "absent_zone",
            "P4",
            {"country": "JP", "postcode": "1000001", "state": "JP13"},
        ),
        ("unknown_coupon", "P4", {"coupon": "notissued"}),
        ("expired_coupon", "P4", {"coupon": "ended"}),
        ("restricted_coupon", "P4", {"coupon": "private"}),
    ]:
        controls[key] = read(sku, **options)
    if route == "cart":
        controls["wrong_variation"] = read("BED", variation_id=ids["P4"])
        controls["missing_rate"] = read("P4", shipping_method="flat_rate:987654")
    controls["before_change"] = read("CHANGES")
    run("terms", cost=15001)
    controls["fee_change"] = read("CHANGES")
    run("update", id=ids["CHANGES"], stock=False)
    controls["stock_change"] = read("CHANGES")
    count = run("orders")["count"]
    if count:
        raise RuntimeError("Unexpected order")
    return {
        "versions": versions,
        "cases": cart_cases,
        "controls": controls,
        "pages": pages,
        "orders": count,
    }


def collect(route):
    with store() as run:
        return observe(run, route)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", choices=["cart", "rest"])
    args = parser.parse_args()
    result = collect(args.route)
    (LAB / (args.route + ".json")).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
