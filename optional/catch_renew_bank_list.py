"""Counterfactual limits inside one watch list at one store. No users inferred."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import catch_renew_bank as bank
from .catch_renew_bank import CACHE, ROOT, digest, need

PLAN = ROOT / "research/catch-renew-bank-list-plan.ko.md"
PLAN_HASH = "92eaf791f2575b19c3fe9d292b49f4c6ef42229bb65600c6f20474210aeb6907"
OUT = ROOT / "results/measured/catch-renew-bank-list.json"
PIN = "e5ae5d20ccd3d0a61f7a6bc1e33c675e7c4a00778b2f947edb49c04aba5c34f8"
SIZES = (4, 16, 64)
RULES = ("alone", "excess", "joint", "excess2", "joint2")


def timetable(panel):
    # A grant calendar and a drop stream. No future discounts in the scheduling inputs.
    for (shop, sku), a in panel.items():
        first = next((t for t, x in enumerate(a) if x > 0), None)
        if first is None:
            continue
        cap = a[first] * 95 // 100
        seen = next((t for t in range(first + 7, len(a), 7) if 0 < a[t] <= cap), None)
        if seen is None:
            continue
        first_day = seen + 1
        actions = [(first_day, 0, sku)]
        actions.extend((d, 1, sku) for d in range(first_day, len(a) - 6, 7))
        prev = a[seen]
        for d in range(first_day, len(a)):
            if a[d] > 0:
                if prev > cap >= a[d]:
                    actions.append((d, 2, sku))
                prev = a[d]
        yield shop, sku, actions


def choose(actions, rule):
    need(rule in RULES)
    starts = {}
    balances = Counter()
    used = Counter()
    paid = set()
    pool = 0
    funded = 0
    together = rule.startswith("joint")
    for d, op, k in actions:
        if op == 0:
            need(k not in starts)
            starts[k] = d
        elif op == 1:
            funded += 1
            if together:
                pool = min(pool + 1, 2 * len(starts))
            elif balances[k] < 2:
                balances[k] += 1
            elif rule.startswith("excess"):
                pool = min(pool + 1, 2)
        else:
            need(op == 2 and d >= starts[k])
            week = k, (d - starts[k]) // 7
            if rule.endswith("2") and used[week] >= 2:
                continue
            if balances[k]:
                balances[k] -= 1
            elif pool:
                pool -= 1
            else:
                continue
            used[week] += 1
            paid.add((d, k))
            need(len(paid) <= funded)
    return paid, max(used.values(), default=0)


def lists(items, size):
    groups = defaultdict(list)
    for shop, sku, events in items:
        groups[shop, sku // size].extend(events)
    totals = {
        r: Counter(
            {
                k: 0
                for k in (
                    "hit",
                    "added",
                    "lost",
                    "peak",
                    "more",
                    "less",
                    "daily",
                    "busy",
                    "shift",
                )
            }
        )
        for r in RULES
    }
    counts = Counter(
        {
            "lists": len(groups),
            "grants": 0,
            "episodes": 0,
            "single": 0,
            "watches": 0,
            "maximum": 0,
        }
    )
    for actions in groups.values():
        actions.sort()
        watches = sum(t == 0 for _, t, _ in actions)
        need(1 <= watches <= size)
        episodes = sum(t == 2 for _, t, _ in actions)
        counts["single"] += watches == 1
        counts["watches"] += watches
        counts["maximum"] = max(watches, counts["maximum"])
        counts["grants"] += len(actions) - watches - episodes
        counts["episodes"] += episodes
        if not episodes:
            continue
        for rule in RULES:
            selected, peak = choose(actions, rule)
            if rule == "alone":
                base = selected
            b = totals[rule]
            b["hit"] += len(selected)
            b["added"] += len(selected - base)
            b["lost"] += len(base - selected)
            b["peak"] = max(b["peak"], peak)
            b["more"] += len(selected) > len(base)
            b["less"] += len(selected) < len(base)
            b["shift"] += bool(base - selected and selected - base)
            daily = Counter(d for d, _ in selected)
            b["daily"] = max(b["daily"], max(daily.values(), default=0))
            b["busy"] += sum(x >= 2 for x in daily.values())
    return {"counts": dict(counts), "policies": {k: dict(v) for k, v in totals.items()}}


def quarter(cache, y, q, ref):
    panel, _, m, rows = bank.read(cache, y, q)
    need(m == ref["meta"] and rows == ref["daily"])
    events = list(timetable(panel))
    return {str(size): lists(events, size) for size in SIZES}


def audit(doc, prior):
    need(doc["plan"] == PLAN_HASH == digest(PLAN) and doc["base"] == bank.PIN)
    need(set(doc["data"]) == set(prior["data"]))
    for label, part in doc["data"].items():
        need(set(part) == set(map(str, SIZES)))
        ref = prior["data"][label]
        for width, rec in part.items():
            c = rec["counts"]
            need(
                0 <= c["single"] <= c["lists"] <= c["watches"]
                and 0 < c["maximum"] <= int(width)
            )
            need(
                all(c[n] == ref["counts"][n] for n in ("grants", "episodes", "watches"))
            )
            rules = rec["policies"]
            baseline = rules["alone"]["hit"]
            need(
                set(rules) == set(RULES)
                and baseline == ref["results"]["now"]["two"]["hit"]
            )
            for rule, r in rules.items():
                need(all(type(v) is int and v >= 0 for v in r.values()))
                need(
                    r["hit"]
                    == baseline + r["added"] - r["lost"]
                    <= min(c["episodes"], c["grants"])
                )
                need(r["daily"] <= c["maximum"] and r["more"] + r["less"] <= c["lists"])
                need(r["peak"] <= (2 if rule.endswith("2") or rule == "alone" else 7))
                if rule in ("alone", "excess", "excess2"):
                    need(r["lost"] == r["less"] == 0)
    return doc


def verified():
    need(digest(OUT) == PIN)
    return audit(json.loads(OUT.read_bytes()), bank.verified())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = verified()
    prior = bank.verified()
    for y, q in bank.QUARTERS:
        key = f"{y}Q{q}"
        part = doc["data"][key]
        if args.replay:
            need(part == quarter(args.cache, y, q, prior["data"][key]))
        print(
            key,
            part["16"]["counts"]["episodes"],
            *[part["16"]["policies"][r]["hit"] for r in RULES],
            flush=True,
        )


if __name__ == "__main__":
    main()
