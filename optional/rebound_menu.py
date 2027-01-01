"""Fixed 5%-off thresholds from all public days, without learning which day was chosen."""

import argparse
import json
from collections import Counter
from pathlib import Path

from tools.sale_times import require, unique

from . import rebound_anchor as anchor
from . import rebound_bounds as bounds
from . import rebound_history as hist
from .fold import digest

OUT = hist.OUT.with_name("rebound-menu.json")
PLAN = hist.PLAN.with_name("rebound-menu-plan.ko.md")
SOURCE = anchor.h.source
PIN = "293889a0da5112b94376672a2289196bfbdf07618f9039d1b2ed335afdd2339c"


def menus(daily, interested):
    return {
        item: sorted(
            {SOURCE.source.amount(d[item], 0) * 95 // 100 for d in daily if d.get(item)}
        )
        for item in interested
    }


def schedules(path, choices):
    """A ceiling admits every integer below it. A fixed menu can have gaps."""
    require(choices and choices == sorted(set(choices)))
    plans = {"menu" + str(w): bounds.schedule(path, choices, 1, w) for w in (1, 4)}
    for w in (1, 4):
        mask = 0
        for t, price in enumerate(path):
            if price is None or price > choices[-1]:
                continue
            prior = [i for i, v in enumerate(path[:t]) if v is not None and v <= price]
            if not prior or prior[-1] - prior[0] < w:
                mask |= 1 << t
        plans["ceiling" + str(w)] = mask
    return plans


def check_path(path, cap, plans, out):
    eligible = [i for i, v in enumerate(path) if v is not None and v <= cap]
    out["pairs"] += 1
    if not eligible:
        return
    out["first"] += 1
    out["second"] += int(len(eligible) > 1)
    for width in (1, 4):
        # If the outage does not cover the first opportunity, it suffices to check the first.
        needed = 1 << eligible[0]
        for start in range(max(0, eligible[0] - width + 1), eligible[0] + 1):
            later = next((i for i in eligible if i >= start + width), None)
            if later is not None:
                needed |= 1 << later
                out["recover" + str(width)] += 1
        for mode in ("ceiling", "menu"):
            require(needed & plans[mode + str(width)] == needed)


def monthly(root, month):
    daily, _, users, slots = anchor.read_source(root, month)
    demand = Counter((sku, cap) for draw, _, sku, cap in users if draw < 10)
    catalog = menus(daily, {sku for sku, _ in demand})
    out = Counter()
    cached = {}
    for (sku, cap), count in demand.items():
        if sku not in cached:
            fee = SOURCE.source.lead.pool.assignment("unsignalled-products", sku)[0] < 5
            path = [None] * SOURCE.N
            for t, _, _, amount, *_ in hist.hist.announcements(slots, sku, fee, 0, 1):
                path[t] = amount
            caps = catalog[sku]
            out["series"] += 1
            out["multiple"] += int(len(caps) > 1)
            out["choices"] += len(caps)
            plans = schedules(path, caps)
            for name, mask in plans.items():
                out["posts_" + name] += mask.bit_count()
            cached[sku] = path, plans
        path, plans = cached[sku]
        require(cap in catalog[sku])
        for name, mask in plans.items():
            out["attempts_" + name] += mask.bit_count() * count
        for _ in range(count):
            check_path(path, cap, plans, out)
    print(month, out["pairs"], out["first"], out["second"], flush=True)
    return dict(out)


def build(root):
    parts = [monthly(root, month) for month in hist.MONTHS]
    return {"plan": digest(PLAN), "months": dict(zip(hist.MONTHS, parts, strict=True))}


def check(data):
    require(data["plan"] == digest(PLAN))
    require(set(data["months"]) == set(hist.MONTHS))
    total = Counter()
    baseline = hist.load()
    for month, rec in data["months"].items():
        require(all(type(n) is int and n >= 0 for n in rec.values()))
        ref = baseline["months"][month]["often"]
        require(rec["series"] == ref["stats"]["publishers"])
        require(rec["first"] == ref["stats"]["hits"])
        require(rec["second"] == rec["recover1"] == ref["depth"]["2"]["skips"][0][0])
        for w in ("1", "4"):
            require(rec["recover" + w] == ref["blackout"][w]["later"])
            for prefix in ("posts_", "attempts_"):
                a, b = (rec[prefix + k + w] for k in ("menu", "ceiling"))
                require(0 <= a <= b <= ref["blackout"][w][prefix[:-1]])
        total.update(rec)
    require(
        [total[k] for k in ("pairs", "first", "second", "recover4")]
        == [8697, 1300, 1251, 4935]
    )
    return dict(total)


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cosmetics", type=Path)
    args = p.parse_args()
    data = load()
    if args.cosmetics:
        require(build(args.cosmetics) == data)
    print(check(data))


if __name__ == "__main__":
    main()
