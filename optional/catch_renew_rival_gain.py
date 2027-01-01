"""Who benefits from supplying a complete price history when a rival supplies less?"""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_rival_asin as base
from .catch_renew_rival_asin import need

OUT = base.OUT.with_name("catch-renew-rival-gain.json")
PIN = "c9f5230eda96b84ad637791cb7746ef418dc622a6f8239e60891ff15e42a1189"
RULES = ("start", "previous", "midpoint", "peak", "peakRun", "last", "lastRun")
CLASSES = ("proven", "onlyA", "onlyB", "either", "joint")
WINNERS = ("A", "B", "tie")
STRATA = ("distinct", "tied")


def evidence():
    raw = base.OUT.read_bytes()
    need(sha256(raw).hexdigest() == base.PIN)
    old = json.loads(raw)
    base.validate(old)
    return old


def sources(old):
    return old["source"] | {
        "prior": base.PIN,
        "pairReader": sha256(Path(base.__file__).read_bytes()).hexdigest(),
        "note": "Simulated seven-step review after first hourly observations. Counts only, no identifiers or raw offers.",
    }


def start_run(values, j, limit):
    while j > 0 and values[j - 1] >= limit:
        j -= 1
    return j


def proof(history, cap):
    """Visible over-cap slots for each limited seller summary. Last two use the cap."""
    need(len(history) == 7)
    over = {j for j, v in enumerate(history) if v > cap}
    boundary = {0, 6} & over
    top = max(history)
    last_peak = max(j for j, v in enumerate(history) if v == top)
    latest = max(over) if over else 0
    peak_run = set(range(start_run(history, last_peak, top), last_peak + 1))
    trailing = set(range(start_run(history, latest, cap + 1), latest + 1))
    return over, {
        "start": {0} & over,
        "previous": boundary,
        "midpoint": boundary | ({3} & over),
        "peak": boundary | ({last_peak} & over),
        "peakRun": boundary | (peak_run & over),
        "last": boundary | ({latest} & over),
        "lastRun": boundary | (trailing & over),
    }


def classify(full_a, full_b, small_a, small_b):
    """Classify a true opportunity by the minimum upgrades that would expose it."""
    need(small_a <= full_a and small_b <= full_b and full_a & full_b)
    if small_a & small_b:
        return "proven"
    a = bool(full_a & small_b)
    b = bool(small_a & full_b)
    if a and b:
        return "either"
    if a:
        return "onlyA"
    if b:
        return "onlyB"
    return "joint"


def report():
    return {
        "population": Counter(
            dict.fromkeys(
                ("reviews", "eligibleNow", "bothPeaks", "falsePeaks", "targets"), 0
            )
        ),
        "rules": {
            r: {key: dict.fromkeys(WINNERS, 0) for key in CLASSES} for r in RULES
        },
    }


def update(data, rows, cap):
    """Always consume the same one final group review. No per-seller reselection."""
    need(len(rows) == 8 and rows[0][0] <= rows[0][1])
    pop = data["population"]
    pop["reviews"] += 1
    a, b = rows[-1]
    if min(a, b) > cap:
        return
    pop["eligibleNow"] += 1
    left, right = zip(*rows[:-1], strict=True)
    if max(left) <= cap or max(right) <= cap:
        return
    pop["bothPeaks"] += 1
    truth = any(min(x, y) > cap for x, y in rows[:-1])
    ia, p = proof(left, cap)
    ib, q = proof(right, cap)
    # Verify the time alignment independently of the price-minimum oracle,
    # including the negative controls where maxima cross at different hours.
    need(bool(ia & ib) == truth)
    need(all(p[r] <= ia and q[r] <= ib for r in RULES))
    if not truth:
        need(all(not (ia & q[k] or p[k] & ib or p[k] & q[k]) for k in RULES))
        pop["falsePeaks"] += 1
        return
    pop["targets"] += 1
    winner = "A" if a < b else "B" if b < a else "tie"
    for rule in RULES:
        key = classify(ia, ib, p[rule], q[rule])
        data["rules"][rule][key][winner] += 1


def measure(old):
    result = {
        "source": sources(old),
        "cases": {name: {k: report() for k in STRATA} for name in base.CAPS},
    }
    for slots in base.archive.products():
        for start in base.BLOCKS:
            if start not in slots:
                continue
            keys = base.pair(slots[start][1])
            if keys is None:
                continue
            rows, reason = base.follow(slots, start, keys)
            if reason != "full":
                continue
            a, b = rows[0]
            stratum = "tied" if a == b else "distinct"
            for name, limit in zip(base.CAPS, (b, a, b * 101 // 100), strict=True):
                update(result["cases"][name][stratum], rows, limit)
    return result


def aggregate(strata):
    total = report()
    for d in strata.values():
        total["population"].update(d["population"])
        for k in RULES:
            for c in CLASSES:
                for w in WINNERS:
                    total["rules"][k][c][w] += d["rules"][k][c][w]
    return total


def count(tab, *classes):
    return sum(sum(tab[c].values()) for c in classes)


def validate(data, old):
    need(data["source"] == sources(old) and set(data["cases"]) == set(base.CAPS))
    for name, strata in data["cases"].items():
        need(set(strata) == set(STRATA))
        for case in strata.values():
            p = case["population"]
            need(all(type(n) is int and n >= 0 for n in p.values()))
            need(
                p["reviews"]
                >= p["eligibleNow"]
                >= p["bothPeaks"]
                == p["targets"] + p["falsePeaks"]
            )
            need(set(case["rules"]) == set(RULES))
            winners = None
            for rule, tab in case["rules"].items():
                need(set(tab) == set(CLASSES))
                for c in CLASSES:
                    need(
                        set(tab[c]) == set(WINNERS)
                        and all(type(n) is int and n >= 0 for n in tab[c].values())
                    )
                now = [sum(tab[c][w] for c in CLASSES) for w in WINNERS]
                need(sum(now) == p["targets"] and (winners is None or winners == now))
                winners = now
                if rule in ("start", "previous", "midpoint"):
                    need(not count(tab, "onlyA", "onlyB", "either"))
            for narrow, wide in (
                ("previous", "midpoint"),
                ("previous", "peak"),
                ("peak", "peakRun"),
                ("previous", "last"),
                ("last", "lastRun"),
            ):
                for subset in (
                    ("proven",),
                    ("proven", "onlyA", "either"),
                    ("proven", "onlyB", "either"),
                ):
                    need(
                        count(case["rules"][narrow], *subset)
                        <= count(case["rules"][wide], *subset)
                    )
        total = aggregate(strata)
        prior = old["comparisons"][name]["resume"]["7"]
        for k, other in [
            ("reviews", "windows"),
            ("eligibleNow", "current"),
            ("bothPeaks", "twoPeaks"),
            ("falsePeaks", "peaksFalse"),
            ("targets", "target"),
        ]:
            need(total["population"][k] == prior[other])
        for r, other in [
            ("start", "endpoints"),
            ("previous", "eitherEdge"),
            ("last", "lastOrEdges"),
            ("lastRun", "lastRunOrEdges"),
        ]:
            need(count(total["rules"][r], "proven") == prior[other])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    old = evidence()
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data, old)
    if args.replay:
        need(data == measure(old))
    totals = aggregate(data["cases"]["higher"])
    print(
        "Same-ASIN disclosure comparisons",
        totals["population"]["reviews"],
        "reviews",
        totals["population"]["targets"],
        "group opportunities",
    )


if __name__ == "__main__":
    main()
