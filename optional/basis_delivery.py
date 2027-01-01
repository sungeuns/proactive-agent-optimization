"""Expected first opportunities under missed offers, retaining only histograms."""

import argparse
import json
from bisect import bisect_right, insort
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from pathlib import Path

from tools.sale_times import require, unique

from . import basis_demand as history
from .fold import digest

PLAN = history.PLAN.with_name("basis-delivery-plan.ko.md")
OUT = history.OUT.with_name("basis-delivery.json")
PIN = "b48b8a0179131a682c359ee65731d353009a373bf06c50ec8de39e98005e0875"
COLUMNS = ("sent", "ack", "sent_end", "ack_end", "sent_hits", "ack_hits")
MODES = ("ten", "often")


def positions(totals, cap, hist):
    # An acknowledged price <= x already suppresses x. An unacknowledged
    # price cannot. The first successful delivery among values <= x would
    # always have been sent, regardless of any prior, more expensive offers.
    prior = []
    eligible = records = 0
    for x in totals:
        if not prior or x < prior[0]:
            hist["sent"][records] += 1
            hist["sent_end"][0] += 1
            records += int(x <= cap)
        hist["ack"][bisect_right(prior, max(cap, x))] += 1
        hist["ack_end"][bisect_right(prior, x)] += 1
        insort(prior, x)
        eligible += int(x <= cap)
    hist["sent_hits"][records] += 1
    hist["ack_hits"][eligible] += 1


def replay(args):
    root, month = args
    _, initial, rows, slots = history.source.load(root, month)
    free = {
        item
        for item in initial
        if history.source.source.lead.pool.assignment("unsignalled-products", item)[0]
        < 5
    }
    result = {}
    for mode in MODES:
        stride = history.source.SCENARIOS[mode][1]
        hist = {name: Counter() for name in COLUMNS}
        for draw, phase, item, cap in rows:
            if draw >= 10:
                continue
            terms = history.announcements(slots, item, item in free, phase, stride)
            positions((r[3] for r in terms), cap, hist)
        result[mode] = {k: [v[i] for i in range(69)] for k, v in hist.items()}
    return month, result


def sources():
    return {
        p.name: digest(p)
        for p in [
            PLAN,
            history.OUT,
            Path(history.__file__),
            Path(history.source.__file__),
        ]
    }


def build(root):
    with ProcessPoolExecutor(2) as pool:
        data = dict(pool.map(replay, [(root, m) for m in history.MONTHS]))
    return {"sources": sources(), "months": data}


def aggregate(data, mode):
    return {
        k: [
            sum(s)
            for s in zip(*(v[mode][k] for v in data["months"].values()), strict=True)
        ]
        for k in COLUMNS
    }


def check(data):
    original = history.load()
    require(
        data["sources"] == sources() and list(data["months"]) == list(history.MONTHS)
    )
    for m, row in data["months"].items():
        require(tuple(row) == MODES)
        for mode, h in row.items():
            base = original[m]["waiver"][mode]["counts"]
            require(
                tuple(h) == COLUMNS
                and all(
                    len(v) == 69 and all(type(n) is int and n >= 0 for n in v)
                    for v in h.values()
                )
            )
            for k in ("sent", "ack"):
                require(
                    sum(h[k + "_hits"]) == base["pairs"]
                    and sum(h[k + "_hits"][1:]) == base["hits"]
                )
                require(h[k][0] == original[m]["delivery"][mode]["total"])
            require(h["sent_end"][0] == h["ack_end"][0] == sum(h["sent_end"]))
            require(sum(h["ack"]) == sum(h["ack_end"]) <= base["pairs"] * 68)
            require(sum(h["sent"]) == sum(h["sent_end"]))


def expected(hist, mode, method, loss, retry="none", keep=False, receipt=False):
    require(
        method in ("sent", "ack")
        and 0 <= loss <= 1
        and retry in ("none", "independent", "same")
    )
    lost = Fraction(loss)
    fail = lost * lost if retry == "independent" else lost

    def ev(name):
        return sum(n * fail**i for i, n in enumerate(hist[name]) if n)

    requests = ev(method + ("_end" if keep else ""))
    attempts = requests * (1 if retry == "none" else 1 + lost)
    counts = hist[method + "_hits"]
    first = sum(counts[1:]) * (1 - fail)
    hits = sum(counts) - ev(method + "_hits")
    agg, prices = history.aggregate(history.load(), "waiver", mode)
    require(sum(counts) == agg["pairs"])
    prep = prices["full", "1", 1]
    cost = 3 * (agg["pairs"] + prep + hits) + attempts
    if receipt:
        cost += requests * (1 - fail)
    direct = history.requests(agg, agg["learn"])
    ratio = (direct * first) / (agg["hits"] * cost)
    return (first, hits, attempts, cost, ratio)


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.cosmetics:
        require(build(args.cosmetics) == data)
    for mode in MODES:
        h = aggregate(data, mode)
        for strategy in ("sent", "ack"):
            for rate in (0, 1, 10, 30):
                for retry in ("none", "independent", "same"):
                    row = expected(h, mode, strategy, Fraction(rate, 100), retry)
                    print(
                        mode, strategy, rate, retry, *(round(float(x), 3) for x in row)
                    )


if __name__ == "__main__":
    main()
