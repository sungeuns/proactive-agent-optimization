"""Read public Store API prices by six routes on two disposable synthetic stores."""

import argparse
import json
import random
from pathlib import Path
from statistics import median

REPORT = Path(__file__).resolve().parents[2] / "results/woo-batch.json"
N = 240
SALES = (48, 160)
WATCHES = (12, 101, 240)
MODES = ("single", "include", "sale", "sale_include", "ceiling", "ceiling_include")
REPEATS = 3
CEILING = 80000


def panel(sales):
    """Fixed, independent shuffles. Price, inventory and watch order stay paired."""
    prices = [79000, 80000, 80001, 90000] * 60
    stock = ["instock"] * 180 + ["outofstock", "onbackorder"] * 30
    rank, watches = list(range(N)), list(range(N))
    for seed, column in enumerate((prices, stock, rank, watches), 100):
        random.Random(seed).shuffle(column)
    products = [(prices[i], rank[i] < sales, stock[i]) for i in range(N)]
    return products, watches


def validate(reply, products):
    """Check actual public fields against product setup before dropping bulky JSON."""
    ids = reply["ids"]
    if len(ids) != N or ids != sorted(set(ids)):
        raise ValueError("Invalid product mapping")
    indices = {k: i for i, k in enumerate(ids)}
    rows = []
    for data in reply["records"]:
        i = indices[data["id"]]
        amount, sale, stock = products[i]
        prices = data["prices"]
        if (
            data["sku"] != f"OW-{i}"
            or prices["currency_code"] != "KRW"
            or prices["currency_minor_unit"] != 0
            or prices["price"] != str(amount)
            or data["on_sale"] is not sale
            or data["is_purchasable"] is not True
            or data["is_in_stock"] is not (stock != "outofstock")
            or data["is_on_backorder"] is not (stock == "onbackorder")
        ):
            raise ValueError(f"Unexpected price or availability for item {i}")
        rows.append(i)
    return rows


def score(products, watches, rows, page_rows):
    if (
        not page_rows
        or sum(page_rows) != len(rows)
        or len(set(rows)) != len(rows)
        or any(not 0 <= n <= 100 for n in page_rows)
        or any(not 0 <= i < N for i in rows)
    ):
        raise ValueError("Incomplete or duplicated page")
    allowed = set(watches)
    eligible = {
        i for i in allowed if products[i][0] <= CEILING and products[i][2] == "instock"
    }
    flagged = {i for i in eligible if products[i][1]}
    return {
        "requests": len(page_rows),
        "returned": len(rows),
        "unwatched": len(set(rows) - allowed),
        "eligible": len(eligible),
        "missed": len(eligible.difference(rows)),
        "eligible_flagged": len(flagged),
        "missed_flagged": len(flagged.difference(rows)),
        "first_response_missed": len(eligible.difference(rows[: page_rows[0]])),
    }


def measure():
    from .runtime import store

    report = {"ceiling_krw": CEILING, "products_per_store": N, "stores": {}}
    for sales in SALES:
        products, ordering = panel(sales)
        with store() as ask:
            if ask("batch", seed=products)["seeded"] != N:
                raise RuntimeError("Incomplete product seed")
            versions = ask("versions")
            if report.setdefault("versions", versions) != versions:
                raise RuntimeError("Software versions changed")
            cases = {str(n): {} for n in WATCHES}
            for repeat in range(REPEATS):
                jobs = [(n, mode) for n in WATCHES for mode in MODES]
                random.Random(200 + repeat).shuffle(jobs)
                for n, mode in jobs:
                    watches = ordering[:n]
                    reply = ask("batch", mode=mode, watch=watches)
                    rows = validate(reply, products)
                    counts = reply["page_rows"]
                    snapshot = {
                        **score(products, watches, rows, counts),
                        "body_bytes": reply["body_bytes"],
                        "page_rows": counts,
                        "returned_indices": rows,
                    }
                    row = cases[str(n)].setdefault(mode, snapshot | {"times_us": []})
                    if any(row[k] != v for k, v in snapshot.items()):
                        raise RuntimeError("Non-timing result changed across runs")
                    row["times_us"].append(reply["elapsed_us"])
                    row["median_us"] = median(row["times_us"])
                print(f"{sales} flagged, pass {repeat + 1}/{REPEATS}", flush=True)
            orders = ask("orders")["count"]
            if orders:
                raise RuntimeError("Unexpected order")
            report["stores"][str(sales)] = {"orders": orders, "watches": cases}
    return report


def stable(report):
    """Reruns compare the data, not noisy host timings."""
    return {
        k: stable(v) if isinstance(v, dict) else v
        for k, v in report.items()
        if k not in ("times_us", "median_us")
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = measure()
    if args.save:
        REPORT.write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    elif stable(result) != stable(json.loads(REPORT.read_bytes())):
        raise SystemExit("Public Store API result changed")
