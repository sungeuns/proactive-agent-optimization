"""Exact distributions over one-shot two-region queues and public update policies."""

import argparse
import json
from collections import Counter
from fractions import Fraction as F
from itertools import combinations, product
from math import comb
from pathlib import Path

from pao.core import require

RESULT = Path(__file__).resolve().parents[1] / "results/turns-order.json"
METHODS = ("equal", "text", "number", "repeat", "refresh", "sample")


def sequences(n):
    for order in combinations(range(2 * n), n):
        yield "".join("J" if i in order else "K" for i in range(2 * n))


def fifo(seq, size, cap):
    """Track unexamined suffix counts and exposed heads left by negative checks."""
    states = Counter({(size, size, 0, 0): 1})
    for z in seq:
        nxt = Counter()
        for (k, j, left, right), n in states.items():
            draw = min(cap - left - right, k + j)
            for a in range(max(0, draw - j), min(k, draw) + 1):
                b = draw - a
                carry_k = 0 if z == "K" else left + a
                carry_j = 0 if z == "J" else right + b
                nxt[k - a, j - b, carry_k, carry_j] += n * comb(draw, a)
        states = nxt
    hist = Counter()
    for (k, j, left, right), n in states.items():
        hist[2 * size - k - j - left - right] += n * comb(k + j, k)
    require(sum(hist.values()) == comb(2 * size, size))
    return hist


def random_each(seq, size, cap):
    """Independent uniform draws from the remaining active watches, without replacement."""
    states = Counter({(size, size): F(1)})
    for z in seq:
        nxt = Counter()
        for (k, j), mass in states.items():
            draw = min(cap, k + j)
            for a in range(max(0, draw - j), min(k, draw) + 1):
                b = draw - a
                probability = F(comb(k, a) * comb(j, b), comb(k + j, draw))
                dest = (k - a, j) if z == "K" else (k, j - b)
                nxt[dest] += mass * probability
        states = nxt
    hist = Counter()
    for (k, j), mass in states.items():
        hist[2 * size - k - j] += mass
    require(sum(hist.values()) == 1)
    return hist


def rotate(size):
    """Each watch is visited once. The K slots and J slots both have size seats."""
    return Counter({2 * i: comb(size, i) ** 2 for i in range(size + 1)})


def distribution(hist):
    total = sum(hist.values())
    avg = sum(k * v for k, v in hist.items()) / F(total)
    return {
        "mean": str(avg),
        "counts": {str(k): str(v) for k, v in sorted(hist.items())},
        "total": str(total),
        "low": min(hist),
        "high": max(hist),
    }


def queues():
    all_fifo = Counter()
    all_shuffled = Counter()
    details = {}
    for seq in sequences(3):
        line = fifo(seq, 12, 4)
        shuffled = random_each(seq, 12, 4)
        all_fifo.update(line)
        all_shuffled.update(shuffled)
        details[seq] = distribution(line)
    return {
        "by_order": details,
        "fifo": distribution(all_fifo),
        "random_each": distribution(all_shuffled),
        "rotate": distribution(rotate(12)),
        "equal": distribution(Counter({12: 1})),
        "current": distribution(Counter({24: 1})),
    }


def packet_stream(seq, errors):
    """The seller sees the true rule. Only the publication or a paid check reveals it."""
    last = "K"
    version = 1
    for actual, issue in zip(seq, errors, strict=True):
        before = version
        version += int(actual != last)
        page, stated = (last, before) if issue else (actual, version)
        signal = before if issue == 2 else version
        yield (page, stated, signal), (actual, version)
        last = actual


def needs_read(method, stated, signal, previous):
    if method == "number":
        return signal != stated
    if method == "repeat":
        return signal != stated or signal <= previous
    return method == "refresh"


def run(packets, mode, charged):
    remaining = {"K": 12, "J": 12}
    extra = customers = samples = hits = first = 0
    seen = set()
    previous = 1
    for (hint, stated, signal), (truth, version) in packets:
        check = needs_read(mode, stated, signal, previous)
        if check:
            extra += 1
            hint, stated = truth, version
        previous = max(previous, stated)
        count = 4 - int(charged and check)
        if mode == "sample":
            samples += 1
            count -= 1
            # The independent sample passes iff its region is the only eligible one.
            if hint != truth:
                hint = "K" if hint == "J" else "J"
        wants = {"K": 2, "J": 2} if mode == "equal" else {hint: count}
        for z, n in wants.items():
            attempted = min(remaining[z], n)
            customers += attempted
            if z == truth:
                remaining[z] -= attempted
                hits += attempted
                if z not in seen:
                    first += attempted
        seen.add(truth)
    require(customers + samples + int(charged) * extra <= 24)
    return hits, extra, customers, samples, first


def stress():
    result = {}
    for charged in (False, True):
        stats = {}
        for seq in sequences(3):
            for errors in product(range(3), repeat=6):
                packets = list(packet_stream(seq, errors))
                late = sum(public[0] != truth[0] for public, truth in packets)
                for mode in METHODS:
                    hits, extra, customers, samples, first = run(packets, mode, charged)
                    for key in ("all", str(late)):
                        row = stats.setdefault(key, {}).setdefault(mode, Counter())
                        row.update(
                            n=1,
                            hits=hits,
                            extra=extra,
                            customers=customers,
                            samples=samples,
                            first=first,
                            complete=int(hits == 24),
                        )
        result["common" if charged else "separate"] = stats
    return result


def get():
    return {"queue": queues(), "rules": stress()}


def describe(data):
    for k, v in data["queue"].items():
        if k != "by_order":
            print(k, v["low"], v["high"], round(float(F(v["mean"])), 4))
    for label, block in data["rules"].items():
        for k, r in sorted(block["all"].items()):
            print(
                label,
                k,
                r["n"],
                *[
                    round(r[x] / r["n"], 4)
                    for x in (
                        "hits",
                        "extra",
                        "customers",
                        "samples",
                        "complete",
                        "first",
                    )
                ],
            )


def canonical(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = get()
    if args.measure:
        with RESULT.open("xb") as f:
            f.write(canonical(report))
    require(canonical(report) == RESULT.read_bytes())
    describe(report)
