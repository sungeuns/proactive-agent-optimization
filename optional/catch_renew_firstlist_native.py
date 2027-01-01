"""Verify synthetic guest WooCommerce collection reads and replay the selection rules."""

import gzip
import hashlib
import json
import re
from pathlib import Path

from .catch_renew_firstpage_native import FIELDS, cost, iso

ROOT = Path(__file__).resolve().parents[1]
NAME = "catch-renew-firstlist-native"
RAW = ROOT / f"results/measured/{NAME}.json"
REPEAT = ROOT / f"results/measured/{NAME}-repeat.json"
OUT = ROOT / f"results/{NAME}.json"
PLAN = ROOT / f"research/{NAME}-plan.ko.md"
EXTENSION = ROOT / f"research/{NAME}-extension.ko.md"
PHP = Path(__file__).with_suffix(".php")
LIVE = Path(__file__).with_name("catch_renew_firstlist_native_live.py")
RUNNER = Path(__file__).with_name("catch_renew_firstlist_native_run.sh")
PINS = {
    PLAN: "3362373592d35113ca2b063d90b9d0783330b95bc1388b4704140131f2cca08c",
    EXTENSION: "929496d8b709ae3f686f3657a1357d9d00468d1788c12c6834b4d1b87eb77470",
    PHP: "a1388112f7e32a019522b3a79e3301b25f46cdc8775a05c0f4664631458b3920",
    LIVE: "d477c59fef5a8a6c0d3d5e90c898c316c6e263d8fcab4f2c3242ab4112792a1f",
    RUNNER: "98b87c7652d5a208786578bcdf8414312666804f0eb90e9afa31faed27b5019f",
    RAW: "a625ff2f9e03c0e0f4c7722cac0604d7d647b0bfcd2f2f5a2a04e04a6f13799f",
    REPEAT: "4d919ce19965847c63ca78d0c41117b81c1ce0e96ee7cfd22747c9d95a46aa19",
}
IN_STOCK = {"stock_status": ["instock"]}
REGULAR = (100000, False, True)


def need(condition):
    if not condition:
        raise ValueError("Inconsistent FirstList Store API observation")


def after(t, column="modified"):
    return {"after": iso(t) + "Z", "date_column": column}


def validate_page(page, n, total, last, params, size, fields):
    args = dict(params, page=n, per_page=size, order="asc", orderby="id")
    if fields:
        args["_fields"] = fields
    need(page["query"] == args and page["status"] == 200)
    need(page["last"] == last and page["total"] == total)
    need(page["pages"] == (total + size - 1) // size)
    need(len(page["rows"]) == min(size, total - (n - 1) * size))
    need(all(type(page[k]) is int and page[k] > 0 for k in ("bytes", "gzip")))
    need(re.fullmatch(r"[0-9a-f]{64}", page["sha256"]))
    if fields == "id":
        body = json.dumps(
            [{"id": x} for x in page["rows"]], separators=(",", ":")
        ).encode()
        need(page["bytes"] == len(body))
        need(page["sha256"] == hashlib.sha256(body).hexdigest())
        need(page["gzip"] == len(gzip.compress(body, compresslevel=9, mtime=0)))


def scan(pages, last, *, size=100, fields=FIELDS, **params):
    """Check observable page invariants. A passing scan can still be stale."""
    need(isinstance(pages, list) and pages and 1 <= size <= 100)
    total = pages[0]["total"]
    need(type(total) is int and 0 <= total <= 120)
    need(len(pages) == max(1, (total + size - 1) // size))
    rows = {}
    for n, page in enumerate(pages, 1):
        validate_page(page, n, total, last, params, size, fields)
        for row in page["rows"]:
            if fields == "id":
                key, value = row, None
            else:
                key, price, sale, available = row
                need(type(price) is int and 0 < price <= 100000)
                need(sale is (price < 100000) and type(available) is bool)
                value = price, sale, available
            need(type(key) is int and key > 0 and key not in rows)
            rows[key] = value
    need(list(rows) == sorted(rows))
    return rows


def confirmed(first, second, t):
    params = after(t - 1) | IN_STOCK
    rows = scan(first, t, size=2, **params)
    need(rows == scan(second, t, size=2, **params))
    need([p["sha256"] for p in first] == [p["sha256"] for p in second])
    return rows


def candidates(rows):
    return {key for key, (_, sale, stock) in rows.items() if sale and stock}


def score(rows, target):
    found = candidates(rows)
    return {
        "correct": len(found & target),
        "stale": len(found - target),
        "missed": len(target - found),
    }


def compare(group, last, params, snapshot, touched, watched, *, phase):
    """Charge the complete request sequence, including the targeted follow-up."""
    expected = {key: snapshot[key] for key in touched}
    needle = {key: expected[key] for key in watched if key in expected}
    need(scan(group["delta"], last, **params) == expected)
    ids = scan(group["ids"], last, fields="id", **params)
    need(list(ids) == touched)
    if needle:
        need(scan(group["details"], last, include=list(needle)) == needle)
    else:
        need(group["details"] == [])
    methods = ["delta", "ids"]
    if phase in ("busy", "editorial"):
        need(scan(group["watchDelta"], last, include=watched, **params) == needle)
        methods.append("watchDelta")
    if phase != "editorial":
        need(
            scan(group["fields"], last)
            == scan(group["full"], last, fields=None)
            == snapshot
        )
        need(
            scan(group["watch"], last, include=watched)
            == {key: snapshot[key] for key in watched}
        )
        sales = {key: v for key, v in snapshot.items() if v[1]}
        need(scan(group["sale"], last, on_sale=True) == sales)
        need(
            scan(group["active"], last, on_sale=True, **IN_STOCK)
            == {key: v for key, v in sales.items() if v[2]}
        )
        methods.extend(["full", "fields", "sale", "active", "watch"])
    costs = {name: cost(group[name]) for name in methods}
    costs["ids_then_details"] = cost(group["ids"] + group["details"])
    return {"listed": len(ids), "watched_in_list": len(needle), "cost": costs}


def race_result(race, fixed, ids, snapshot):
    t = race["t"]
    delta = after(t - 1)
    before = {ids[i - 1]: (80000 + i, True, True) for i in range(2, 8)}
    a, b, c = ids[:3]
    edits = [[key, *v, t] for key, v in before.items()]
    need(race["edits"] == edits + [[key, *snapshot[key], t] for key in (a, b, c)])
    # The filtered stream has perfectly consistent page metadata across the swap.
    mixed = race["available"]
    initial = scan(mixed, t, size=2, **delta, **IN_STOCK)
    need(initial == before)
    recovered = confirmed(fixed["available"], fixed["confirm"], t)
    need(recovered == {key: snapshot[key] for key in ids[:7] if key != b})
    # Without stock filtering the collection grows, causing a detectable duplicate.
    moved = race["plain"]
    need(len(moved) == 4)
    for n, page in enumerate(moved, 1):
        validate_page(page, n, 6 if n == 1 else 7, t, delta, 2, FIELDS)
    need(moved[0]["rows"] == mixed[0]["rows"])
    need(moved[1:] == fixed["plain"][1:])
    need(
        scan(fixed["plain"], t, size=2, **delta)
        == {key: snapshot[key] for key in ids[:7]}
    )
    seen = [row[0] for p in moved for row in p["rows"]]
    target = candidates(snapshot)
    return {
        "filtered_first_pass": score(initial, target),
        "filtered_after_restart": score(recovered, target),
        "filtered_first_pass_cost": cost(mixed),
        "filtered_first_plus_two_complete_rereads": cost(
            mixed + fixed["available"] + fixed["confirm"]
        ),
        "plain_duplicates": len(seen) - len(set(seen)),
        "plain_missing": len(set(ids[:7]) - set(seen)),
        "sale_out_of_stock": sum(
            sale and not stock for _, sale, stock in snapshot.values()
        ),
    }


def evaluate(store):
    v = store["versions"]
    zone = v["timezone"]
    need(
        v["wordpress"] == "7.2"
        and v["woocommerce"] == "11.4.1"
        and zone in ("UTC", "Asia/Seoul")
    )
    ids = store["seed"]
    need(ids == sorted(set(ids)) and len(ids) == 120)
    watched = ids[:8]
    t = store["race"]["t"]
    # Compute ground truth independently from the preset price and stock changes.
    snapshot = dict.fromkeys(ids, REGULAR)
    for i in (1, 2, 4, 5, 6, 7):
        snapshot[ids[i - 1]] = (80000 + i, True, i != 2)
    fixed = store["fixed"]
    changes = {k: snapshot[k] for k in ids[:7]}
    strict = scan(fixed["strict"], t, **after(t))
    need(not strict)
    need(not scan(fixed["gmt"], t, **after(t, "modified_gmt")))
    gmt = scan(fixed["gmtOverlap"], t, **after(t - 1, "modified_gmt"))
    need(gmt == (changes if zone == "UTC" else {}))
    watch = {k: snapshot[k] for k in watched}
    hide = store["hidden"]
    need(store["hide"] == [True])
    need(
        scan(hide["delta"], t, **after(t - 1))
        == {k: v for k, v in changes.items() if v[2]}
    )
    need(
        scan(hide["watch"], t, include=watched)
        == {k: v for k, v in watch.items() if v[2]}
    )
    cursor = t
    stock = []
    for op, step, available in (("empty", "sold", False), ("fill", "back", True)):
        state = (100000, False, available)
        now = store[op][-1]
        need(now > cursor and store[op] == [ids[7], *state, now])
        single = {ids[7]: state}
        need(scan(store[step]["delta"], now, **after(now - 1)) == single)
        need(scan(store[step]["watch"], now, include=watched) == watch | single)
        cursor = now
        stock.append(available)
    noise = store["noise"]
    need([r[:4] for r in noise] == [[key, *REGULAR] for key in ids[20:]])
    stamps = [row[-1] for row in noise]
    need(stamps == sorted(stamps) and cursor < stamps[0])
    last = stamps[-1]

    def count_dispatches(value):
        if isinstance(value, dict):
            return 1 if "query" in value else sum(map(count_dispatches, value.values()))
        if isinstance(value, list):
            return sum(map(count_dispatches, value))
        return 0

    header = store["editorial"]["watchDelta"][0]["last"]
    return {
        "zone": zone,
        "catalog": len(ids),
        "dispatches": count_dispatches(store),
        "modified_gmt_overlap": len(gmt),
        "modified_overlap": len(changes),
        "modified_strict": len(strict),
        "stock_only_transitions": stock,
        "hidden_missing_from_watch": len(watched) - hide["watch"][0]["total"],
        "race": race_result(store["race"], fixed, ids, snapshot),
        "sparse": compare(
            fixed, t, after(t - 1), snapshot, ids[:7], watched, phase="sparse"
        ),
        "busy": compare(
            store["busy"],
            last,
            after(t - 1),
            snapshot,
            watched + ids[20:],
            watched,
            phase="busy",
        ),
        "editorial": compare(
            store["editorial"],
            last,
            after(cursor),
            snapshot,
            ids[20:],
            watched,
            phase="editorial",
        ),
        "watch_header_advanced_without_match": header > cursor,
    }


def summary(rows):
    need([row["versions"]["timezone"] for row in rows] == ["UTC", "Asia/Seoul"])
    return [evaluate(row) for row in rows]


def replay():
    for path, digest in PINS.items():
        need(hashlib.sha256(path.read_bytes()).hexdigest() == digest)
    original, repeat = (json.loads(path.read_bytes()) for path in (RAW, REPEAT))
    need(max(x["race"]["t"] for x in original) < min(x["race"]["t"] for x in repeat))
    report = summary(original)
    need(report == summary(repeat))
    return {
        "scope": "Synthetic simple products, internal guest REST dispatch, serialized response bytes only",
        "evidence": [PINS[RAW], PINS[REPEAT]],
        "total_dispatches": 2 * sum(row["dispatches"] for row in report),
        "total_products_seeded": 2 * sum(row["catalog"] for row in report),
        "per_run": report,
    }


def frozen():
    report = replay()
    need(report == json.loads(OUT.read_bytes()))
    return report


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))
