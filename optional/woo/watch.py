"""Verify the public planning and review tool against fresh disposable stores."""

import argparse
import json

from tools.woo_watch import plan, shortlist

from .batch import SALES, WATCHES, N, panel
from .probe import ROOT, guest

REPORT = ROOT / "results/woo-watch.json"
WATCH = ROOT / "examples/woo-watch.json"
PAGE = ROOT / "examples/woo-response.json"


def watch(product, sku, limit=80000, amount=0):
    return {"id": product, "sku": sku, "limit_krw": limit, "max_discount_krw": amount}


def inspect(ask, rows):
    requests = plan(rows)
    pages = [ask("watch", path=req) for req in requests]
    result = shortlist(rows, pages)
    if result["unknown"]:
        raise RuntimeError("Unexpected ambiguity")
    return (
        {
            "requests": len(requests),
            "items": len(rows),
            "counts": {k: len(v) for k, v in result.items()},
        },
        result,
        pages,
    )


def benchmark(sale):
    from .runtime import store

    products, order = panel(sale)
    with store() as ask:
        ask("batch", seed=products)
        ids = ask("watch", op="ids")
        if len(set(ids)) != N:
            raise ValueError("Missing product IDs")
        cases = []
        for size in WATCHES:
            for varying in (False, True):
                rows = []
                expected = set()
                for i in order[:size]:
                    limit = (79000, 80000, 85000)[i % 3] if varying else 80000
                    cap = 5000 if varying and i % 5 == 0 else 0
                    rows.append(watch(ids[i], f"OW-{i}", limit, cap))
                    price, _, stock = products[i]
                    if stock == "instock" and price - cap <= limit:
                        expected.add(ids[i])
                summary, actual, _ = inspect(ask, rows)
                if set(actual["confirm_cart"]) != expected:
                    raise RuntimeError("Candidate loss or extra")
                cases.append(summary | {"varying": varying, "agrees": True})
        return {"sale_count": sale, "cases": cases, "orders": ask("orders")["count"]}


def example():
    from .runtime import store

    with store() as ask:
        items = [
            {"sku": sku, "price": amount, "regular": 150000, "stock": sku != "GONE"}
            for sku, amount in (
                ("QUALIFY", 100000),
                ("FEE", 99999),
                ("HIGH", 110001),
                ("GONE", 85000),
            )
        ]
        ids = ask("seed", items=items, before_coupon=True)["ids"]
        rows = [watch(ids[r["sku"]], r["sku"], 100000, 10000) for r in items]
        summary, actual, pages = inspect(ask, rows)
        totals = {r["sku"]: guest(ask, r["id"])["total"] for r in rows}
        return (
            rows,
            pages[0],
            {
                "summary": summary,
                "result": actual,
                "guest": totals,
                "orders": ask("orders")["count"],
            },
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    watches, page, small = example()
    stores = [benchmark(s) for s in SALES]
    for path, record in (
        (WATCH, watches),
        (PAGE, page),
        (REPORT, {"stores": stores, "example": small}),
    ):
        text = json.dumps(record, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        if args.save:
            path.write_text(text, encoding="utf8")
        elif path.read_text(encoding="utf8") != text:
            raise SystemExit("Watch evidence changed")
    print(small)
