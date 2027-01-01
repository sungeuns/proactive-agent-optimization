"""Recompute the unit inventory, independent guest outcomes, chronology and JSON costs offline."""

import json
from pathlib import Path

from tools.sale_times import require

REPORT = Path(__file__).resolve().parents[1] / "results/scarcity-woo.json"
CASES = ((1, False, 100), (2, False, 20), (3, False, 20), (1, True, 20), (3, True, 20))
ADD = "cart/add-item"
UPDATE = "cart/update-customer"
EMPTY = "woocommerce_rest_product_out_of_stock"
PRICES = {
    "price": "97500",
    "regular_price": "125000",
    "sale_price": "97500",
    "price_range": None,
    "currency_code": "KRW",
    "currency_symbol": "₩",
    "currency_minor_unit": 0,
    "currency_decimal_separator": ".",
    "currency_thousand_separator": ",",
    "currency_prefix": "₩",
    "currency_suffix": "",
}


def same(a, b):
    require(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def stamp(value, lower=0, upper=10**15):
    require(type(value) is int and lower <= value <= upper)
    return value


def size(value):
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode())


def low(qty, hidden):
    return qty if not hidden and qty <= 2 else None


def verify_snapshot(snapshot, qty, hidden, after, last_epoch):
    require(set(snapshot) == {"begin", "inventory", "call", "product"})
    begin = stamp(snapshot["begin"], after)
    left = stamp(snapshot["call"][1], begin)
    right = stamp(snapshot["call"][2], left + 1)
    epoch = stamp(snapshot["inventory"]["at"], last_epoch)
    same(
        snapshot["inventory"],
        {
            "units": qty,
            "stored": qty,
            "status": "instock" if qty else "outofstock",
            "held": 0,
            "reservations": 0,
            "orders": 0,
            "low": 2,
            "format": "no_amount" if hidden else "",
            "hold": 60,
            "at": epoch,
        },
    )
    product = {
        "id": 10,
        "sku": "LAST-LAMP",
        "on_sale": True,
        "prices": PRICES,
        "is_purchasable": True,
        "is_in_stock": qty > 0,
        "is_on_backorder": False,
        "low_stock_remaining": low(qty, hidden),
    }
    same(snapshot["product"], product)
    same(snapshot["call"], ["products", left, right, 200, 0, size([product])])
    return right, epoch


def expected(qty, hidden, adding):
    if adding and not qty:
        return {"reject": EMPTY}
    return {
        "count": 1,
        "id": 10,
        "sku": "LAST-LAMP",
        "quantity": 1,
        "low": low(qty, hidden),
        "maximum": qty or 9999,
        "errors": [] if qty else [EMPTY],
        "unit": "97500",
        "shipping": "2500",
        "total": "100000",
        "valid": qty > 0,
    }


def verify_batch(batch, qty, hidden, n, adding, after, workers):
    require(set(batch) == {"begin", "done", "unique", "rows"})
    begin = stamp(batch["begin"], after)
    done = stamp(batch["done"], begin + 1)
    require(len(batch["rows"]) == n)
    stages = ["cart", UPDATE, ADD] if adding else ["cart"]
    same(batch["unique"], [n] * len(stages))
    events = []
    traffic = []
    for row in batch["rows"]:
        require(set(row) == {"calls", "seen"})
        previous = begin
        for event, route in zip(row["calls"], stages, strict=True):
            left = stamp(event[1], previous, done)
            right = stamp(event[2], left + 1, done)
            previous = right
            events.extend(((left, 1), (right, -1)))
            status = (201 if qty else 400) if route == ADD else 200
            request = {"cart": 0, UPDATE: 152, ADD: 22}[route]
            # Frozen single-item fixture sizes. The projected archive does not
            # contain the complete private cart, so these are regression checks.
            if adding and route != ADD:
                length = 1009 if route == "cart" else 1019
            elif status == 400:
                length = 170
            else:
                length = (2872 if qty else 3035) + (
                    3 if low(qty, hidden) is None else 0
                )
            same(event, [route, left, right, status, request, length])
            traffic.append(event)
        same(row["seen"], expected(qty, hidden, adding))
    depth = peak = 0
    for _, change in sorted(events):
        depth += change
        peak = max(peak, depth)
    require(depth == 0 and peak <= workers)
    return {
        "calls": len(traffic),
        "request": sum(x[4] for x in traffic),
        "body": sum(x[5] for x in traffic),
        "ms": done - begin,
        "peak": peak,
        "valid": sum(int(row["seen"].get("valid", False)) for row in batch["rows"]),
    }


def verify(report):
    same(sorted(report), sorted(["versions", "workers", "waves", "distinct_openings"]))
    require(
        report["versions"]["woocommerce"] == "11.4.1"
        and report["versions"]["wordpress"] == "7.2"
    )
    same(report["workers"], 3)
    same(report["distinct_openings"], sum(n + 2 for _, _, n in CASES))
    readings = []
    after = epoch = 0
    for row, (qty, hidden, n) in zip(report["waves"], CASES, strict=True):
        same([row["qty"], row["hidden"], row["guests"]], [qty, hidden, n])
        summary = {"qty": qty, "hidden": hidden, "guests": n}
        sample_bytes = 0
        steps = (
            "setup",
            "before",
            "fresh",
            "after_add",
            "repeat",
            "after_repeat",
            "drop",
            "zero",
            "existing_zero",
            "new_zero",
            "after_zero",
            "restore",
            "back",
            "existing_back",
            "new_back",
            "after_back",
        )
        same(sorted(row), sorted([*steps, "qty", "hidden", "guests"]))
        for event in steps:
            x = row[event]
            if event in ("setup", "drop", "restore"):
                left, right = x
                after = stamp(right, stamp(left, after) + 1)
            elif event in (
                "before",
                "after_add",
                "after_repeat",
                "zero",
                "after_zero",
                "back",
                "after_back",
            ):
                units = 0 if event in ("zero", "after_zero") else qty
                after, epoch = verify_snapshot(x, units, hidden, after, epoch)
                sample_bytes += x["call"][5]
            else:
                count = n if event in ("fresh", "repeat", "existing_zero") else 1
                summary[event] = verify_batch(
                    x,
                    0 if event.endswith("_zero") else qty,
                    hidden,
                    count,
                    event in ("fresh", "new_zero", "new_back"),
                    after,
                    report["workers"],
                )
                after = x["done"]
        ages = [row["drop"][1] - x["calls"][-1][2] for x in row["repeat"]["rows"]]
        summary.update(
            public_bytes=sample_bytes,
            excess=max(0, summary["repeat"]["valid"] - qty),
            age_at_drop_ms=[min(ages), max(ages)],
            recent_at_drop={
                str(t): sum(a < t for a in ages) for t in (1000, 3000, 9000)
            },
        )
        readings.append(summary)
    return readings


def replay(report):
    """Two aligned rechecks with a known stable stock state, no live shared relay."""
    results = verify(report)
    totals = {name: [0, 0] for name in ("initial", "direct", "per_device", "shared")}
    stale = {"http_and_price": 0, "also_check_low": 0, "check_errors": 0}

    def add(name, count, length):
        totals[name][0] += count
        totals[name][1] += length

    for wave, metrics in zip(report["waves"], results, strict=True):
        add("initial", metrics["fresh"]["calls"], metrics["fresh"]["body"])
        for snap, phase in (("after_add", "repeat"), ("zero", "existing_zero")):
            n = wave["guests"]
            packet = wave[snap]
            add("direct", n, metrics[phase]["body"])
            for name, multiplier in (("per_device", n), ("shared", 1)):
                add(name, multiplier, multiplier * packet["call"][5])
                if packet["product"]["is_in_stock"]:
                    add(name, n, metrics[phase]["body"])
        for row in wave["existing_zero"]["rows"]:
            x = row["seen"]
            if row["calls"][0][3] == 200 and x["total"] == "100000":
                stale["http_and_price"] += 1
                stale["also_check_low"] += int(x["low"] != 0)
                stale["check_errors"] += int(not x["errors"])
    return {"calls_and_response_bytes": totals, "stale_passes": stale}


def read():
    raw = REPORT.read_bytes()
    report = json.loads(raw)
    require(
        raw
        == json.dumps(report, ensure_ascii=False, separators=(",", ":")).encode()
        + b"\n"
    )
    return report


if __name__ == "__main__":
    source = read()
    print(
        json.dumps({"measurements": verify(source), "replay": replay(source)}, indent=2)
    )
