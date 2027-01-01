"""Apply actual Store API call sequences to hypothetical delivery terms on public prices."""

import argparse
import json
from collections import Counter

from .basket_history import (
    MONTHS,
    ROOT,
    SWITCH,
    canonical,
    cheaper,
    demand,
    load,
    quotes,
)
from .basket_history import (
    RESULT as REFERENCE,
)
from .woo.basket import REPORT as LAB

RESULT = ROOT / "results/basket-actions.json"
NAMES = ("two", "undo", "early", "possible", "uncertain", "informed", "joint")


def units():
    calls = {}
    for trial in json.loads(LAB.read_bytes())["rows"]:
        for r in trial["lanes"].values():
            for check in r["checks"]:
                steps = check["steps"]
                key = steps[-1][0]
                calls.setdefault(key, len(steps))
                demand(calls[key] == len(steps))
    return tuple(
        calls[t] for t in ("cart/add-item", "cart/apply-coupon", "cart/remove-coupon")
    )


def screening(p, threshold, cap):
    """Use only the listed price and terms shared by both possible policies."""
    low = quotes(p, threshold, True)
    high = quotes(p, threshold, False)
    if min(low) > cap:
        return None, None
    known = cheaper(low) if cheaper(low) == cheaper(high) else None
    return int(low[0] > cap), known


def plans(p, threshold, cap, truth, weights):
    """Actual totals are observed only by paying for the corresponding actions."""
    a, b, c = weights
    first, fixed = screening(p, threshold, cap)
    none = (0, None)
    possible = none if first is None else (b if first else a, first)
    # A fresh cart reveals its plain total at add-item and both at apply-coupon.
    cheap = cheaper(truth)
    restore = (b if cheap else c, cheap)
    early = (a, 0) if truth[0] <= cap else (b, 1)
    uncertain = restore if fixed is None else (b if fixed else a, fixed)
    # Only the informed planner gets the current rule before the private request.
    known = (b if cheap else a, cheap)
    return (
        (a + b, cheap),
        restore,
        early,
        possible,
        uncertain if first is not None else none,
        known if truth[cheap] <= cap else none,
        (0, cheap),
    )


def compute(shops, change, reference):
    out = {name: Counter() for name in NAMES}
    weights = units()
    init = reference["registration_batches"]
    for shop in shops:
        for line, count in shop.items():
            initial = quotes(line[0], 1000, False)
            cap = min(initial) * 95 // 100
            init += count * weights[1 if cheaper(initial) else 2]
            attempts = Counter()
            for day, p in enumerate(line[1:], 1):
                if not p:
                    continue
                truth = quotes(p, 1000, change and day >= SWITCH)
                valid = min(truth) <= cap
                for k, (cost, take) in zip(
                    NAMES, plans(p, 1000, cap, truth, weights), strict=True
                ):
                    selected = take is not None and truth[take] <= cap
                    demand(selected == valid)
                    if take is not None:
                        attempts[k] += 1
                    out[k].update(
                        actions=cost * count,
                        first=int(selected) * count,
                        cheapest=int(selected and truth[take] == min(truth)) * count,
                        observed=int(take is not None) * count,
                    )
                if valid:
                    break
            for k in NAMES:
                out[k]["max_rounds"] = max(out[k]["max_rounds"], attempts[k])
    for name, row in out.items():
        row["batches"] = (
            0 if name in ("undo", "early", "two") else reference["full_joint_batches"]
        )
        row["including_setup"] = init + row["batches"] + row["actions"]
        row["setup"] = init
    return out


def measure():
    history = json.loads(REFERENCE.read_bytes())
    out = {}
    for month in MONTHS:
        shops, _ = load(
            ROOT / "artifacts/prices-grocery" / f"pricecatcher_{month}.csv", month
        )
        for changed in (False, True):
            key = "1000-drift" if changed else "1000-fixed"
            reference = history[month]["cases"][key]["totals"]
            out[month + "-" + key] = compute(shops, changed, reference)
    return out


def verify(data):
    ref = json.loads(REFERENCE.read_bytes())
    demand(len(data) == 4 and units() == (4, 5, 6))
    for month in MONTHS:
        for key in ("1000-fixed", "1000-drift"):
            rows = data[month + "-" + key]
            base = ref[month]["cases"][key]["totals"]
            demand(set(rows) == set(NAMES))
            for k, r in rows.items():
                demand(
                    r["setup"] == rows["undo"]["setup"]
                    and r["actions"] + r["batches"] + r["setup"] == r["including_setup"]
                )
                demand(r["first"] == base["first"] and r["cheapest"] <= r["first"])
                if k not in ("possible", "early"):
                    demand(r["first"] == r["cheapest"])
            demand(rows["two"]["actions"] == 9 * base["full_pair_quotes"] // 2)
            demand(rows["informed"]["observed"] == base["first"])
            demand(rows["joint"]["batches"] == base["full_joint_batches"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    result = (
        measure() if args.measure or args.replay else json.loads(RESULT.read_bytes())
    )
    verify(result)
    if args.measure:
        with RESULT.open("xb") as dest:
            dest.write(canonical(result))
    else:
        demand(RESULT.read_bytes() == canonical(result))
    for key, row in result["2026-11-1000-drift"].items():
        print(key, dict(row))
