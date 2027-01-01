"""Reconstruct stock races using distinct Woo responses, active rows and inventory reads."""

import hashlib
import json
import subprocess
import sys
from collections import Counter
from itertools import combinations, permutations
from pathlib import Path
from statistics import median

from .woo import runtime

ROOT = runtime.ROOT
HERE = Path(__file__).resolve().parent
PLAN = ROOT / "research/catch-renew-contend-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-contend.json"
PLAN_SHA = "14421a52bf8eea545feb571611689e5344185185ba269fb46c01309a71ce34d0"
RAW_SHA = "ae801be1463cb528602b3c4af4dc166fe7a69e5cf3e3cb09f79a22fe893f5d81"
PIN = "8e5c3549c8d34a147e3368774c75518b23bcaf1ce3fd21de7801d04952447828"
GROUPS = {
    "last": (1, 1, "A A A A"),
    "three": (3, 1, "A A A A"),
    "pairs": (3, 1, "AA AA AA AA"),
    "mixed": (3, 1, "AA A AA A"),
    "bundle": (4, 1, "AB BA AB BA"),
    "split": (1, 1, "AB BA A B"),
}
PAUSE = "intervention"
CODES = {
    "ok",
    "woocommerce_product_not_enough_stock",
    "woocommerce_product_out_of_stock",
}


def need(x):
    if not x:
        raise ValueError("Inconsistent stock hold record")


def encode(doc):
    return (
        json.dumps(doc, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    need(sha(PLAN.read_bytes()) == PLAN_SHA)
    paths = [
        PLAN,
        HERE / "catch_renew_contend.php",
        HERE / "catch_renew_contend_live.py",
        HERE / "catch_renew_contend_run.sh",
        HERE / "woo" / "bootstrap.php",
        HERE / "woo" / "patch.php",
        Path(runtime.__file__),
    ]
    return {
        str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in paths
    } | runtime.PACKAGES


def units(label):
    return [label.count(k) for k in "AB"]


def fits(label, left):
    return all(n <= q for n, q in zip(units(label), left, strict=True))


def remaining(ledger, stock):
    return [q - sum(r[i] for r in ledger) for i, q in enumerate(stock)]


def max_orders(stock, orders):
    for k in range(len(orders), 0, -1):
        if any(fits("".join(batch), stock) for batch in combinations(orders, k)):
            return k
    return 0


def serial_sets(stock, orders):
    possibilities = set()
    for order in permutations(range(len(orders))):
        taken = []
        for i in order:
            if fits(orders[i], remaining([units(orders[j]) for j in taken], stock)):
                taken.append(i)
        possibilities.add(tuple(sorted(taken)))
    return possibilities


def check_cart(cart, label):
    need(cart[0] == [200, [0, 0], 0, 0])
    seen = ""
    for row, letter in zip(cart[1:], dict.fromkeys(label), strict=True):
        seen += letter * label.count(letter)
        if row[0] != 201:
            need(row == cart[-1] and row[0] in (400, 409))
            return False
        need(row == [201, units(seen), len(seen), 30000 * len(seen)])
    return True


def attempt(event, i, orders, after, paused=False):
    label = orders[i]
    need(event["index"] == i and event["request"] == label and event["result"] in CODES)
    need(after <= event["start"] <= event["end"])
    expected = sorted(set(label))
    names = []
    tick = event["start"]
    for k, ts in event["queries"]:
        need(tick <= ts <= event["end"])
        names.append(k)
        tick = ts
    need(names and names == expected[: len(names)])
    if event["result"] == "ok":
        need(names == expected)
    if paused:
        need(names == ["A", "B"] and tick <= event["resume"] <= event["end"])
    else:
        need(event["resume"] == 0)
    return event["end"]


def clean(value, stock, n, after):
    need(after <= value["start"] <= value["end"])
    need(
        value["inventory"] == [[q, q, 0] for q in stock]
        and value["counts"] == [n, n, 0]
    )
    return value["end"]


def snapshot(value, stock, n, after):
    need(after <= value["start"] <= value["end"])
    ledger = value["ledger"]
    need(
        len(ledger) == n
        and all(
            len(item) == 2 and all(type(k) is int and k >= 0 for k in item)
            for item in ledger
        )
    )
    need(value["counts"] == [n, n, sum(q > 0 for row in ledger for q in row)])
    need(
        value["inventory"]
        == [[s, s, sum(row[i] for row in ledger)] for i, s in enumerate(stock)]
    )
    return value["end"]


def stage(ledger, attempts, orders, stock):
    rest = remaining(ledger, stock)
    complete = [i for i, label in enumerate(orders) if ledger[i] == units(label)]
    yes = [i for i, r in enumerate(attempts) if r["result"] == "ok"]
    partial = [i for i, item in enumerate(ledger) if any(item) and i not in complete]
    return {
        "complete": complete,
        "remaining": rest,
        "over": min(rest) < 0,
        "partial": partial,
        "mismatch": complete != yes,
    }


def validate_wave(row, j, after):
    forced = j >= 36
    name = PAUSE if forced else list(GROUPS)[j % 6]
    a, b, pattern = (1, 1, "AB A B") if forced else GROUPS[name]
    orders = pattern.split()
    n = len(orders)
    stock = [a, b]
    need((row["j"], row["orders"], row["stock"]) == (j, orders, stock))
    setup = row["init"]
    need(
        after <= setup["at"]
        and setup["counts"] == [n, n, 0]
        and setup["engines"] == ["InnoDB"] * 2
    )
    guests = row["guests"]
    need(len(guests) == (2 if forced else 4))
    times = []
    entered = []
    prechecked = []
    attempts = []
    for i, g in enumerate(guests):
        need(setup["at"] <= g["start"] <= g["ready"] <= g["gate"])
        need(g["inventory"] == [[q, q, 0] for q in stock])
        prechecked.append(check_cart(g["cart"], orders[i]))
        it = g["attempt"]
        times.append(attempt(it, i, orders, g["gate"], forced and i == 0))
        entered.append(it["start"])
        attempts.append(it)
    if forced:
        t = attempt(row["block"], 2, orders, max(g["ready"] for g in guests))
        attempts.append(row["block"])
        t = snapshot(row["blocked"], stock, n, t)
        need(t <= guests[0]["gate"])
        t = snapshot(row["during"], stock, n, attempts[0]["queries"][-1][-1])
        need(t <= guests[1]["gate"])
        t = snapshot(row["waiting"], stock, n, times[1])
        need(t <= attempts[0]["resume"])
    else:
        need(len({g["gate"] for g in guests}) == 1)
    t = snapshot(row["settled"], stock, n, max(times))
    observed = stage(row["settled"]["ledger"], attempts, orders, stock)
    failures = [k for k, x in enumerate(attempts) if x["result"] != "ok"]
    need(failures)
    retry = 1 if forced else failures[0]
    t = attempt(row["retry"], retry, orders, t)
    t = snapshot(row["retried"], stock, n, t)
    refreshed = list(attempts)
    refreshed[retry] = row["retry"]
    again = stage(row["retried"]["ledger"], refreshed, orders, stock)
    scenes = [observed, again]
    result = {
        "j": j,
        "group": name,
        "carts": sum(prechecked),
        "granted": observed["complete"],
        "left": observed["remaining"],
        "retry": retry,
        "retry_ok": retry in again["complete"],
    }
    if forced:
        base = [[0, 0], [0, 0], [0, 1]]
        partial = [[1, 0], [0, 0], [0, 1]]
        result.update(
            {
                "observed_partial": row["blocked"]["ledger"] == base
                and row["during"]["ledger"] == row["waiting"]["ledger"] == partial,
                "cleaned": row["settled"]["ledger"] == base,
                "denied": failures == [0, 1],
                "pause_us": attempts[0]["resume"] - attempts[0]["queries"][-1][-1],
            }
        )
    else:
        t = clean(row["released"], stock, n, t)
        t = attempt(row["again"], retry, orders, t)
        t = snapshot(row["restored"], stock, n, t)
        blank = [{"result": "inactive"} for _ in orders]
        blank[retry] = row["again"]
        restored = stage(row["restored"]["ledger"], blank, orders, stock)
        scenes.append(restored)
        result.update(
            {
                "restored": retry in restored["complete"],
                "spread_us": max(entered) - min(entered),
                "overlap_us": max(0, min(times) - max(entered)),
                "fit_after": [
                    k for k in failures if fits(orders[k], observed["remaining"])
                ],
                "maximum": max_orders(stock, orders),
                "serial": tuple(observed["complete"]) in serial_sets(stock, orders),
            }
        )
    result.update(
        {k: sum(bool(s[k]) for s in scenes) for k in ("partial", "over", "mismatch")}
    )
    clean(row["closed"], stock, 0, t)
    return result


def summarize(rows):
    widths = [r["spread_us"] for r in rows]
    return {
        "rounds": len(rows),
        "starts": len(rows) * 4,
        "cart_matches": sum(r["carts"] for r in rows),
        "held": sum(len(r["granted"]) for r in rows),
        "one_more_fits": sum(len(r["fit_after"]) for r in rows),
        "order_maximum": sum(r["maximum"] for r in rows),
        "not_serial": sum(not r["serial"] for r in rows),
        "active_retry": sum(r["retry_ok"] for r in rows),
        "after_release": sum(r["restored"] for r in rows),
        "coincident": sum(r["overlap_us"] > 0 for r in rows),
        "within_5ms": sum(t <= 5000 for t in widths),
        "spread_us": [min(widths), median(widths), max(widths)],
        "overlap_us": [
            min(r["overlap_us"] for r in rows),
            median(r["overlap_us"] for r in rows),
            max(r["overlap_us"] for r in rows),
        ],
        "winner_counts": dict(
            sorted(Counter(str(len(r["granted"])) for r in rows).items())
        ),
        **{key: sum(r[key] for r in rows) for key in ("partial", "over", "mismatch")},
    }


def signals(label, inventory):
    """Post hoc comparisons on pre-attempt stock only. Real carts may change after a read."""
    stock = [s for s, _, _ in inventory]
    left = [s - h for s, _, h in inventory]
    return {
        "on_hand": fits(label, stock),
        "one": fits("".join(sorted(set(label))), left),
        "quantity": fits(label, left),
    }


def replay(records, rows):
    """Reclassify real attempts, without assuming a counterfactual queue or costs."""
    points = {"before": [], "active": [], "released": [], "pause": []}
    for batch, r in zip(records, rows, strict=True):
        orders = batch["orders"]
        k = r["retry"]
        if r["group"] == PAUSE:
            points["pause"].append(
                (signals(orders[k], batch["settled"]["inventory"]), r["retry_ok"])
            )
            continue
        for i, guest in enumerate(batch["guests"]):
            points["before"].append(
                (signals(orders[i], guest["inventory"]), i in r["granted"])
            )
        points["active"].append(
            (signals(orders[k], batch["settled"]["inventory"]), r["retry_ok"])
        )
        points["released"].append(
            (signals(orders[k], batch["released"]["inventory"]), r["restored"])
        )
    totals = {}
    for phase, events in points.items():
        totals[phase] = {}
        for method in ("on_hand", "one", "quantity"):
            totals[phase][method] = {
                "total": len(events),
                "would_attempt": sum(signals[method] for signals, _ in events),
                "would_fail": sum(signals[method] and not ok for signals, ok in events),
                "would_miss": sum(not signals[method] and ok for signals, ok in events),
            }
    return totals


def analyze(raw):
    versions = raw["versions"]
    need(
        versions["wordpress"] == "7.2"
        and versions["db_schema"] == versions["woocommerce"] == "11.4.1"
    )
    need(len(raw["rows"]) == 39)
    last = 0
    rows = []
    for j, row in enumerate(raw["rows"]):
        rows.append(validate_wave(row, j, last))
        last = row["closed"]["end"]
    plain, paused = rows[:36], rows[36:]
    by_group = {k: summarize([r for r in plain if r["group"] == k]) for k in GROUPS}
    return {
        "analysis": rows,
        "exploratory": replay(raw["rows"], rows),
        "by_group": by_group,
        "ordinary": summarize(plain),
        "intervention": {
            k: sum(r[k] for r in paused)
            for k in (
                "carts",
                "observed_partial",
                "denied",
                "cleaned",
                "retry_ok",
                "partial",
                "over",
                "mismatch",
            )
        },
    }


def package(raw):
    return {
        "sources": sources(),
        "raw_sha256": sha(encode(raw)),
        "raw": raw,
        **analyze(raw),
    }


def audit(doc):
    need(sha(encode(doc["raw"])) == doc["raw_sha256"] == RAW_SHA)
    need(doc == package(doc["raw"]))
    return doc["ordinary"], doc["intervention"]


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        source = subprocess.check_output(
            ["sh", HERE / "catch_renew_contend_run.sh"], cwd=ROOT
        )
        sys.stdout.buffer.write(encode(package(json.loads(source))))
    elif len(sys.argv) == 1:
        print(audit(read()))
    else:
        raise SystemExit("Usage: python3 -B -m optional.catch_renew_contend [--live]")
