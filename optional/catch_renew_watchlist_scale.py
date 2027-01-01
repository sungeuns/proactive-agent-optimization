"""Counterfactuals for one shared list. Candidate counts only, with no desktop."""

import json
from pathlib import Path

from tools.offerwatch_renew_watchlist import Item
from tools.offerwatch_renew_watchlist_agent import candidates, wake

OUT = Path(__file__).resolve().parents[1] / "results/catch-renew-watchlist-scale.json"


def replay(width, period, publish, quantum=0, life=None, interest=100):
    """100 products start at 3-second intervals. The first snapshot is after signup."""
    start = 1800000000
    opt = {
        i: {
            "id": i,
            "sku": str(i),
            "base": 125000,
            "cap": 100000,
            "added": start - 1,
            "until": start + 3600,
        }
        for i in range(1, interest + 1)
    }
    t = start + 0.12
    visits = 0
    seen = []
    while opt and t < start + 602:
        at = int(t)
        products = {}
        for i in range(1, 101):
            begin = start + i * 3
            end = begin + width
            active = begin <= at < end
            dated = active or (at < begin and publish)
            in_stock = life is None or at < begin + life
            products[i] = Item(
                i,
                str(i),
                120000,
                95000 if active else 120000,
                5000,
                in_stock,
                *([95000, begin, end] if dated else [None] * 3),
            )
        visits += 1
        received = t + 0.12
        for item, _ in candidates(products, at, list(opt.values()), received):
            del opt[item.id]
            seen.append(round((received - item.start) * 1000))
        if at >= start + 300 or not opt:
            break
        due = wake(products, received, t + period)
        if quantum and due < t + period:
            events = [x for x in products.values() if x.start and x.start > received]
            # Batch publicly announced starts until half of the earliest window at most.
            cutoff = min(
                due + quantum, min(x.start + (x.end - x.start) / 2 for x in events)
            )
            due = min(
                t + period,
                max(
                    [due] + [x.start + 0.35 for x in events if x.start + 0.35 <= cutoff]
                ),
            )
        t = due
    return {
        "gets": visits,
        "candidates": len(seen),
        "maxLagMs": max(seen, default=None),
    }


def results():
    data = {}
    for width, stock in [(2, None), (60, None), (300, None), (1800, None), (300, 5)]:
        data[f"sale{width}_stock{stock or 'full'}"] = {
            "fixed": replay(width, 300, False, life=stock),
            "preview": replay(width, 300, True, life=stock),
            "fast": replay(width, 2, False, life=stock),
            "batch30": replay(width, 300, True, 30, stock),
            "batch150": replay(width, 300, True, 150, stock),
        }
    return data


def main():
    if results() != json.loads(OUT.read_bytes()):
        raise ValueError("counterfactual changed")
    print("25 timing and inventory counterfactuals reproduced")


if __name__ == "__main__":
    main()
