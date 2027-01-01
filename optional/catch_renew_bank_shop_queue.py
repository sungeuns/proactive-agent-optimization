"""Exhaust all initial queue orders for the seven event-producing SKUs."""

import json
from collections import Counter
from itertools import permutations

from . import catch_renew_bank_shop_pool as pool

lab, need = pool.lab, pool.need
PIN = "04a65cc9488298c6b987a40cd95e3a558e9989a54784e2ca6e77c24f2527d85c"
PLAN = lab.ROOT / f"research/{lab.BASE}-queue-plan.ko.md"
OUT = lab.OUT.with_name(lab.BASE + "-queue.json")
STYLES = ("listed", "fair", "duration")


def public_days(public):
    n = len(lab.SKUS)
    prior = [lab.CAP] * n
    opened = [None] * n
    last = [1] * n
    for t, row in enumerate(public):
        active = []
        for i, (total, held) in enumerate(row):
            if total > lab.CAP or held:
                if opened[i] is not None:
                    last[i] = t - opened[i]
                    opened[i] = None
            elif prior[i] > lab.CAP:
                opened[i] = t
            if opened[i] is not None:
                active.append((i, opened[i], last[i]))
            prior[i] = total
        yield active


def run(active, style, ranks):
    need(style in STYLES)
    counts = [0] * len(lab.SKUS)
    paid = [-1] * len(lab.SKUS)
    balance = 0
    late = 0
    for t, live in enumerate(active):
        if t % 7 == 0:
            balance = min(balance, 8) + 8
        if not balance or not live:
            continue
        pending = []
        for i, start, period in live:
            if paid[i] == start:
                continue
            key = (
                period if style == "duration" else 0,
                counts[i] if style != "listed" else 0,
                ranks[i],
                i,
                start,
            )
            pending.append(key)
        for *_, i, start in sorted(pending)[: min(2, balance)]:
            counts[i] += 1
            paid[i] = start
            late += t > start
            balance -= 1
    return sum(counts), sum(bool(c) for c in counts), late


def build(doc):
    need(lab.digest(PLAN) == PIN and lab.digest(pool.PLAN) == pool.PIN)
    lab.check(doc)
    stores = []
    for shop in doc["stores"]:
        days = list(lab.panel(shop, "settled"))
        live = list(public_days([[(v, h) for v, h, _ in r] for r in days]))
        # Every available public candidate in this fixture coincides with the independent cart episode.
        truth = pool.windows(days)
        need({i for i, _ in truth} == set(range(7)))
        need(
            {(i, s, t) for t, r in enumerate(live) for i, s, _ in r}
            == {(i, s, t) for (i, s), ts in truth.items() for t in ts}
        )
        stores.append(live)
    hist = {}
    for style in STYLES:
        out = Counter()
        for ranks in permutations(range(7)):
            values = [run(active, style, ranks) for active in stores]
            out[tuple(sum(x) for x in zip(*values, strict=True))] += 1
        hist[style] = [[*k, v] for k, v in sorted(out.items())]
    return {"plan": PIN, "source": lab.PIN, "hist": hist}


def check():
    need(lab.digest(lab.OUT) == lab.PIN)
    result = build(json.loads(lab.OUT.read_bytes()))
    need(result == json.loads(OUT.read_bytes()))
    for style, rows in result["hist"].items():
        need(sum(row[3] for row in rows) == 5040)
        high = sum(n for hits, covered, _, n in rows if hits == 62 and covered == 14)
        print(
            style,
            rows[0][0],
            rows[-1][0],
            min(r[1] for r in rows),
            max(r[1] for r in rows),
            high,
        )


if __name__ == "__main__":
    check()
