"""Check each paired WooCommerce replay and score independent receipt and screen clocks."""

import argparse
import json
import re
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/markup-shipping.json"
PLAN = ROOT / "research/markup-shipping-plan.ko.md"
REFERENCE = OUT.with_name("counter-woo.json")
RUNS = ("first", "repeat")
KEYS = ("10", "11", "12", "13")
METHODS = ("A", "B", "C", "D", "retry")
ROUNDS = (
    ("before", "sale", "shipping"),
    ("before_again", "sale_again", "shipping_again"),
    ("close", "reprice"),
)
PHASES = (*ROUNDS[0], "fee", *ROUNDS[1], *ROUNDS[2])
READS = (*ROUNDS[0][1:], *ROUNDS[1][1:], "reprice", "fee")
HOLDS = (650000, 745000, 750000)
LIMIT = 100000
END = 750000
PAGE = ("start", "loaded", "parsed")
CART = ("quote", "checked")
ALERT = ("sent", "received", "append", "frame", "shown")


def need(ok):
    if not ok:
        raise ValueError("Inconsistent WooCommerce shipping replay")


def measured(run):
    return OUT.parent / "measured" / f"markup-shipping-{run}.json"


def pages(rows):
    """Compare this run's cart terms with the independent earlier page survey."""
    native = json.loads(REFERENCE.read_bytes())["phases"]
    result = {}
    for (phase, key), row in zip(product(PHASES, KEYS), rows, strict=True):
        need((row["phase"], row["key"]) == (phase, key))
        cart = native[phase][key]["cart"]
        for name, value in cart.items():
            need(type(row[name]) is type(value) and row[name] == value)
        need(row["total"] == row["unit"] + row["shipping"] + row["fee"])
        need(row["same_text"] is True)
        need(len(row["sha256"]) == len(set(row["sha256"])) == 4)
        need(all(re.fullmatch("[0-9a-f]{64}", h) for h in row["sha256"]))
        a, b, c, d = row["bytes"]
        need(all(type(n) is int and n > 0 for n in row["bytes"]) and b > a)
        rate = row["shipping"]
        added = ',"shippingRate":' + json.dumps(
            {"@type": "MonetaryAmount", "value": rate, "currency": "KRW"},
            separators=(",", ":"),
        )
        visible = f'<p data-shipping="KR">배송비 {rate:,}원</p>'
        need(c - b == len(added) and d - a == len(visible.encode()))
        result[phase, key] = row
    return result


def lane(event, page, method, available, hold=0):
    """Reconstruct the allowed actions before inspecting the submitted clocks."""
    shipping = page["shipping"] if method in ("C", "D") else None
    need(type(event["unit"]) is int and event["unit"] == page["unit"])
    need(type(event["shipping"]) is type(shipping) and event["shipping"] == shipping)
    check = available and page["unit"] + (shipping or 0) <= LIMIT
    send = check and page["total"] <= LIMIT
    clocks = PAGE + (CART if check else ()) + (ALERT if send else ())
    need(set(event) == {*PAGE, *CART, *ALERT, "unit", "shipping", "sku", "total"})
    previous = 0
    for name in clocks:
        now = event[name]
        need(type(now) is int and now >= previous)
        previous = now
    for name in set(CART + ALERT).difference(clocks):
        need(event[name] is None)
    if send:
        need(event["sent"] >= hold and event["sku"] == page["sku"])
        need(type(event["total"]) is int and event["total"] == page["total"])
    else:
        need(event["sku"] is None and event["total"] is None)
    return Counter(
        checks=int(check),
        received=int(send and event["received"] < END),
        shown=int(send and event["shown"] < END),
        invalid=int(send and event["received"] >= END),
    )


def audit(run, data):
    need(
        data["run"] == run
        and data["plan_sha256"] == sha256(PLAN.read_bytes()).hexdigest()
    )
    need(re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", data["browser"]))
    records = pages(data["pages"])
    trials = {}
    order = METHODS if run == "first" else METHODS[::-1]
    for (phase, key), row in zip(product(READS, KEYS), data["trials"], strict=True):
        need((row["phase"], row["key"]) == (phase, key))
        need(set(row["lanes"]) == set(METHODS))
        starts = [row["lanes"][method]["start"] for method in order]
        need(all(type(t) is int for t in starts) and starts == sorted(starts))
        order = order[1:] + order[:1]
        trials[phase, key] = row["lanes"]

    watches = []
    for (registration, *phases), key in product(ROUNDS, KEYS):
        need(records[registration, key]["total"] > LIMIT)
        eligible = any(records[phase, key]["total"] <= LIMIT for phase in phases)
        scores = {method: Counter() for method in METHODS}
        sizes = Counter()
        skew = 0
        for phase in phases:
            inputs = trials[phase, key]
            page = records[phase, key]
            for method, event in inputs.items():
                score = scores[method]
                available = (
                    score["checks"] < (2 if method == "retry" else 1)
                    and not score["received"]
                    and not score["invalid"]
                )
                score.update(lane(event, page, method, available))
                variant = "A" if method == "retry" else method
                sizes[method] += page["bytes"]["ABCD".index(variant)]
            starts = [event["start"] for event in inputs.values()]
            skew = max(skew, max(starts) - min(starts))
        watches.append((eligible, scores, sizes, skew))

    fee = {method: Counter() for method in METHODS}
    for key in KEYS:
        row = records["fee", key]
        need(row["fee"] > 0)
        for method, event in trials["fee", key].items():
            fee[method].update(lane(event, row, method, True))
            estimate = row["unit"] + (event["shipping"] or 0)
            fee[method]["wrong_if_no_cart"] += int(
                estimate <= LIMIT and estimate != row["total"]
            )
            fee[method]["over_limit_if_no_cart"] += int(
                estimate <= LIMIT < row["total"]
            )

    boundary = {str(hold): Counter() for hold in HOLDS}
    for hold, row in zip(HOLDS * 3, data["boundary"], strict=True):
        need(type(row["hold"]) is int and row["hold"] == hold)
        boundary[str(hold)].update(
            lane(row["lane"], records["shipping", "11"], "C", True, hold)
        )
    return watches, fee, boundary


def combined(rows, keys):
    sums = {key: Counter() for key in keys}
    for row in rows:
        for key, score in row.items():
            sums[key].update(score)
    return sums


def summary(results):
    watches = [w for group, _, _ in results for w in group]
    positive = [scores for eligible, scores, _, _ in watches if eligible]
    paired = {}
    for left, right in (("A", "B"), ("B", "C"), ("A", "D"), ("C", "D"), ("A", "retry")):
        counts = Counter(left_only=0, right_only=0, both=0, neither=0)
        for scores in positive:
            a, b = (scores[k]["received"] for k in (left, right))
            counts[("neither", "right_only", "left_only", "both")[2 * a + b]] += 1
        paired[left + "_vs_" + right] = counts
    return {
        "eligible": len(positive),
        "watches": len(watches),
        "totals": combined((w[1] for w in watches), METHODS),
        "paired": paired,
        "max_start_skew_us": max(w[3] for w in watches),
        "bytes": {k: sum(w[2][k] for w in watches) for k in METHODS},
        "fee": combined((x[1] for x in results), METHODS),
        "boundary": combined((x[2] for x in results), map(str, HOLDS)),
    }


def report():
    raw = {run: measured(run).read_bytes() for run in RUNS}
    data = {run: json.loads(payload) for run, payload in raw.items()}
    audits = {run: audit(run, record) for run, record in data.items()}
    need(data["first"]["trials"] != data["repeat"]["trials"])
    pooled = summary(list(audits.values()))
    example = [
        {k: row[k] for k in ("unit", "shipping", "total")}
        for row in data["first"]["pages"]
        if row["phase"] in ("sale", "shipping") and row["key"] == "11"
    ]
    return {
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "references": {REFERENCE.name: sha256(REFERENCE.read_bytes()).hexdigest()},
        "measured_sha256": {
            run: sha256(payload).hexdigest() for run, payload in raw.items()
        },
        "deadline_us": END,
        "runs": {k: summary([value]) for k, value in audits.items()},
        "pooled": pooled,
        "web": {k: pooled[k] for k in ("watches", "eligible", "totals")}
        | {"example": example},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    if json.loads(OUT.read_bytes()) != doc:
        raise SystemExit("Inconsistent paired shipping results")
    print("Recorded receipt and display checks verified", doc["web"])


if __name__ == "__main__":
    main()
