"""Real Store API cart totals under synthetic quantity promotions. No checkout."""

import json
import re
import sys
import tempfile
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_suffix(".php").resolve()
RESULT = ROOT / "results/measured/catch-renew-offercheck-woo.json"
PIN = "3793d689660b96a8a287dc5651e0c69197cfe0f5db86b2353eab98e01af8b14a"
FIRST = "7bfec81a1db7c79b9e800cd1533d70e59566d00571c1eff4c7609c96ad07b9dc"
CAP = 277001
# Catalogue A, B, actual pair rule, displayed pair, round half up before multiplication.
PLAN = [
    [96000, 97000, None, None, False],
    [96000, 97000, 180000, 180000, False],
    [96000, 97000, 180000, 180000, False],
    [96000, 97000, None, None, False],
    [96000, 97000, 180001, 180001, False],
    [96000, 97000, 180002, 180002, False],
    [97000, 97000, 180001, 180001, False],
    [97000, 97001, 180001, 180001, False],
    [90000, 97000, None, None, False],
    [96000, 97000, None, None, False],
    [96000, 97000, 180001, 180001, True],
    [96000, 97000, 180001, 180001, False],
    [96000, 97000, None, 180001, False],
    [96000, 97000, 180001, None, False],
    [96000, 97000, None, None, False],
    [96000, 97000, 180000, 180000, False],
]
# Last three carts are quantity controls, never inputs to a 2+1 watch.
ORDERS = [
    [[0, 2], [1, 1]],
    [[1, 1], [0, 2]],
    [[0, 1], [1, 1], [0, 1]],
    [[0, 1], [1, 1]],
    [[0, 3], [1, 1]],
    [[0, 2], [1, 2]],
]


def need(ok):
    if not ok:
        raise ValueError("OfferCheck cart mismatch")


def run(reverse):
    from optional import catch_renew_clerk_live as lab
    from tests.test_catch_renew_rulebell_woo import SEED

    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="z") as root:
        folder = Path(root) / "tmp"
        folder.mkdir()
        tmp = SimpleNamespace(
            TemporaryDirectory=lambda **kw: tempfile.TemporaryDirectory(
                dir=folder, prefix=kw["prefix"]
            )
        )
        with (
            patch.object(lab.runtime, "tempfile", tmp),
            lab.store(Path(root)) as (_, call),
        ):

            def invoke(script):
                res = call("eval", script)
                if res.returncode or res.stderr:
                    raise RuntimeError("Local WooCommerce fixture failed")
                return res.stdout.strip()

            need(invoke(SEED) == b"ready")
            rows = []
            order = ORDERS[::-1] if reverse else ORDERS
            require = f"require {json.dumps(str(FIXTURE))};"
            versions = None
            for record in PLAN:
                code = f'$role="write";$plan={json.dumps(record)};'
                current = json.loads(invoke(code + require))
                need(versions in (None, current))
                versions = current
                code = f'$role="read";$orders={json.dumps(order)};'
                row = json.loads(invoke(code + require))
                if reverse:
                    row["carts"].reverse()
                rows.append(row)
            return {"versions": versions, "reverse": reverse, "rows": rows}


def collect():
    return {"plan": PLAN, "orders": ORDERS, "shops": [run(False), run(True)]}


def display_total(row):
    a, b = row["units"]
    if row["text"] is None:
        return a * 2 + b
    match = re.fullmatch(r"2개 합계 ([1-9][0-9]{0,2}(?:,[0-9]{3})*)원", row["text"])
    need(match)
    pair = int(match[1].replace(",", ""))
    need(a < pair <= 2 * a)
    return pair + b


def expected(plan, seq):
    """Independent integer reconstruction of each intermediate, line and final amount."""
    a, b, pair, _, round_each = plan
    n = [0, 0]
    steps = []
    for i, qty in seq:
        n[i] += qty
        left = n[0] * a
        shown = a
        if pair and n[0] == 2:
            shown = (pair + 1) // 2
            left = 2 * shown if round_each else pair
        right = n[1] * b
        steps.append(left + right)
    return {
        "steps": steps,
        "lines": [[n[0], shown, left], [n[1], b, right]],
        "total": steps[-1],
        "raw": [[6, left * 1_000_000 // n[0]], [6, b * 1_000_000]],
    }


def check(data):
    need(
        set(data) == {"orders", "plan", "shops"}
        and data["plan"] == PLAN
        and data["orders"] == ORDERS
    )
    for reverse, shop in zip([False, True], data["shops"], strict=True):
        need(shop["reverse"] is reverse and shop["versions"][:2] == ["7.2", "11.4.1"])
        need(set(shop) == {"rows", "versions", "reverse"})
        for record, row in zip(PLAN, shop["rows"], strict=True):
            ad = record[3]
            need(set(row) == {"units", "text", "carts"} and row["units"] == record[:2])
            need(row["text"] == (None if ad is None else f"2개 합계 {ad:,}원"))
            for seq, actual in zip(ORDERS, row["carts"], strict=True):
                need(
                    json.dumps(actual, sort_keys=True)
                    == json.dumps(expected(record, seq), sort_keys=True)
                )
    left, right = data["shops"]
    need(left["rows"] == right["rows"] and left["versions"] == right["versions"])


def entries(values, cap):
    return {i for i in range(1, len(values)) if values[i - 1] > cap >= values[i]}


def precise(cart):
    amount = 0
    for (count, _, _), (digits, raw) in zip(cart["lines"], cart["raw"], strict=True):
        subtotal, remainder = divmod(count * raw, 10**digits)
        need(remainder == 0)
        amount += subtotal
    return amount


def counts(want, detected, probes):
    return {
        "correct": len(want & detected),
        "miss": len(want - detected),
        "false": len(detected - want),
        "carts": probes,
    }


def compare(rows, truth, cap):
    want = entries(truth, cap)
    methods = {
        "catalogue": [2 * r["units"][0] + r["units"][1] for r in rows],
        "label": list(map(display_total, rows)),
        "cart_units": [sum(n * p for n, p, _ in r["carts"][0]["lines"]) for r in rows],
        "cart_precise": [precise(r["carts"][0]) for r in rows],
        "cart_lines": [sum(line[2] for line in r["carts"][0]["lines"]) for r in rows],
    }
    result = {"entries": sorted(i + 1 for i in want)}
    cached = []
    public_probes = 0
    last = None
    for row in rows:
        key = (row["units"], row["text"])
        if key != last:
            last = key
            cached.append(row["carts"][0]["total"])
            public_probes += 1
        else:
            cached.append(cached[-1])
    methods["public_change"] = cached
    for name, series in methods.items():
        probes = len(rows) if name.startswith("cart_") else 0
        if name == "public_change":
            probes = public_probes
        selected = entries(series, cap)
        result[name] = counts(want, selected, probes) | {
            "price_errors": sum(a != b for a, b in zip(truth, series, strict=True)),
            "budget_errors": sum(
                (a <= cap) != (b <= cap) for a, b in zip(truth, series, strict=True)
            ),
        }
        if name == "label":
            result["label_confirm_now"] = counts(
                want,
                {i for i in selected if methods["cart_lines"][i] <= cap},
                len(selected),
            )
    return result


def analyze(data):
    check(data)
    rows, held = [s["rows"] for s in data["shops"]]
    truth = [r["carts"][1]["total"] for r in held]
    # Supplementary sweep. Between adjacent observed or inferred prices,
    # every comparison with an integer budget is invariant.
    thresholds = sorted(
        set(truth)
        | set(map(display_total, rows))
        | {sum(n * p for n, p, _ in r["carts"][0]["lines"]) for r in rows}
        | {2 * r["units"][0] + r["units"][1] for r in rows}
    )
    intervals = []
    for lo, hi in pairwise(thresholds):
        if lo >= max(truth):
            break
        case = compare(rows, truth, lo)
        intervals.append(
            [
                lo,
                hi - 1,
                len(case["entries"]),
                *[
                    case[k]["correct"]
                    for k in ("catalogue", "label", "cart_units", "public_change")
                ],
            ]
        )
    return {
        "versions": data["shops"][0]["versions"],
        "carts": len(data["shops"]) * len(rows) * len(ORDERS),
        "adds": len(data["shops"]) * len(rows) * sum(map(len, ORDERS)),
        "whole": {
            str(cap): compare(rows, truth, cap) for cap in (CAP - 1, CAP, CAP + 1)
        },
        "first_10": compare(rows[:10], truth[:10], CAP),
        "intervals": intervals,
        "hidden": [
            i + 1
            for i in range(1, len(rows))
            if rows[i]["units"] == rows[i - 1]["units"]
            and rows[i]["text"] == rows[i - 1]["text"]
            and truth[i] != truth[i - 1]
        ],
    }


def frozen():
    raw = RESULT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    # The second capture added raw prices. Its other fields must reproduce
    # the first capture, including every intermediate cart amount.
    original = json.loads(raw)
    for shop in original["shops"]:
        for row in shop["rows"]:
            for cart in row["carts"]:
                del cart["raw"]
    first = json.dumps(original, ensure_ascii=False, separators=(",", ":")) + "\n"
    need(sha256(first.encode()).hexdigest() == FIRST)
    return json.loads(raw)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"]):
        sys.exit("usage: python3 -B -S -m optional.catch_renew_offercheck_woo [--live]")
    data = collect() if sys.argv[1:] else frozen()
    print(json.dumps(analyze(data), sort_keys=True, indent=2))
