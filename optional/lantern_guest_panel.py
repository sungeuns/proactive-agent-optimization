"""Compare guest cart checks for overlapping watches on daily historical prices."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import groupby, pairwise
from pathlib import Path

from . import lantern_tap_filter as prior

peak = prior.peak
OUT = prior.OUT.with_name("lantern-guest-panel.json")
PLAN = prior.PLAN.with_name("lantern-guest-panel-plan.ko.md")
PIN = "71447e9ae18ed20e8b3a85ecb9d791b3de54062cccb31bbbfdbcd2e6de6efb70"
DAYS = 21
SIZES = (0, 1, 3, 5, 10, 12, 25, 100, 1000)
COVER = (100, 10, 1)


def need(ok):
    if not ok:
        raise ValueError("Inconsistent guest check panel")


def tally(pairs):
    """Count eligible start dates per decline, including returns below a cap."""
    need(len(pairs) == DAYS + 1)
    need(all(type(u) is type(f) is int and u > 0 and f >= 0 for u, f in pairs))
    prices = [u + f for u, f in pairs]
    caps = [v * 95 // 100 for v in prices[:-1]]
    first = signals = changes = 0
    hits = []
    for i, (before, after) in enumerate(pairwise(prices), 1):
        changes += before != after
        if before <= after:
            continue
        eligible = sum(after <= cap < before for cap in caps[:i])
        need(bool(eligible) == prior.relevant(prices[:i], after, (5,)))
        first += after <= caps[0] < before
        signals += eligible > 0
        hits.append(eligible)
    edits = sum(a != b for a, b in pairwise(pairs))
    return (edits, changes, len(hits), signals, first), hits


def analyze(rows, run):
    start, end = map(peak.prior.day_number, peak.patrol.WINDOWS[int(run)])
    profiles = Counter()
    targets = Counter()
    for _, days in peak.prior.products(rows):
        tracks = defaultdict(dict)
        for date, (_, offers, _) in days.items():
            if start <= date <= end:
                for seller, offer in offers.items():
                    if not isinstance(offer, str):
                        tracks[seller][date] = offer
        for track in tracks.values():
            left = min(track)
            dates = range(left, left + DAYS + 1)
            if not all(d in track and track[d][2:] == track[left][2:] for d in dates):
                continue
            profile, hits = tally([track[d][:2] for d in dates])
            profiles[profile] += 1
            targets.update(hits)
    return {
        "profiles": peak.pack(profiles),
        "eligible_dates": [targets[i] for i in range(DAYS + 1)],
    }


def replay(path):
    with gzip.open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    need(digest == peak.prior.verify()["source"]["daily_sha256"])
    out = {}
    with gzip.open(path, "rb") as f:
        lines = (line.rstrip(b"\n").split(b"\t") for line in f)
        for key, rows in groupby(lines, key=lambda row: row[0]):
            if key != b"#":
                run = key.decode()
                need(run in ("1", "2") and run not in out)
                out[run] = analyze(rows, run)
    return out


def summary(sample, ref, depth):
    targets = sample["eligible_dates"]
    need(len(targets) == DAYS + 1 and all(type(v) is int and v >= 0 for v in targets))
    profiles = sample["profiles"]
    need(profiles == sorted(profiles))
    need(len({tuple(row[:-1]) for row in profiles}) == len(profiles))
    out = Counter()
    for row in profiles:
        need(all(type(v) is int for v in row))
        edits, changes, drops, signals, first, count = row
        need(0 <= first <= signals <= drops <= changes <= edits <= DAYS and count > 0)
        out["tracks"] += count
        out["edits"] += count * edits
        out["changed"] += count * changes
        out["drops"] += count * drops
        out["five_signals"] += count * signals
        out["target"] += count * first
        out["no_drop"] += count * (drops == 0)
        out["no_eligible_date"] += count * (signals == 0)
        out["no_edit"] += count * (edits == 0)
    out["five_crossings"] = sum(i * n for i, n in enumerate(targets))
    need(out["drops"] == sum(targets) and out["five_signals"] == sum(targets[1:]))
    need(out["edits"] == depth["pairs"]["records"])
    need(out["changed"] == depth["totals"]["records"])
    for k in ("tracks", "changed", "drops", "five_signals", "target", "five_crossings"):
        need(out[k] == ref[k])
    return dict(out)


def requests(hist, n):
    """Expectations over independent registrations, with replacement."""
    need(type(n) is int and 0 <= n <= max(SIZES))
    days = len(hist) - 1
    need(days > 0 and all(type(v) is int and v >= 0 for v in hist))
    # Enumerate the number of registration tuples that produce no new entry.
    choices = days**n
    some = sum(c * (choices - (days - m) ** n) for m, c in enumerate(hist))
    individual = Fraction(n * sum(m * c for m, c in enumerate(hist)), days)
    shared = Fraction(some, choices)
    need(0 <= shared <= min(individual, sum(hist[1:])))
    return individual, shared


def threshold(mean, observations, carts):
    """First strict win, then first at least 10x and 100x reduction in starts."""
    need(mean > 0 and observations >= 0 and carts > 0)
    result = {"less": 1 + carts // mean}
    for k in (10, 100):
        target = (k - 1) * observations + k * carts
        result[str(k)] = -(-target // mean)
    return result


def rounded(values):
    return {k: round(float(v), 4) for k, v in values.items()}


def model(metrics, targets, pct):
    need(type(pct) is int and pct in COVER)
    coverage = Fraction(pct, 100)
    observations = {
        "cart_only": 0,
        "on_change": metrics["tracks"] + metrics["edits"],
        "daily": (DAYS + 1) * metrics["tracks"],
    }
    seller = {"every": metrics["drops"], "filtered": metrics["five_signals"]}
    mean = requests(targets, 1)[0] * coverage
    limits = {
        name: {mode: threshold(mean, b, c) for mode, c in seller.items()}
        for name, b in observations.items()
    }
    rows = {}
    for n in SIZES:
        clients, host = requests(targets, n)
        costs = dict(seller, individual=coverage * clients, host=coverage * host)
        need(costs["individual"] == n * mean)
        rows[str(n)] = {
            name: rounded({mode: b + value for mode, value in costs.items()})
            for name, b in observations.items()
        }
    return {"minimum_n": limits, "starts": rows}


def package(source):
    need(set(source) == {"1", "2"})
    ref = prior.verify()["results"]
    depth = peak.verify()["results"]
    results = {}
    for run, sample in source.items():
        metrics = summary(sample, ref[run], depth[run]["21"]["depth"])
        first = metrics["target"]
        histograms = {
            "uniform": sample["eligible_dates"],
            "first": [metrics["drops"] - first, first],
        }
        results[run] = {
            "history": metrics,
            "models": {
                mode: {str(p): model(metrics, hist, p) for p in COVER}
                for mode, hist in histograms.items()
            },
        }
    return {
        "credit": peak.patrol.CREDIT,
        "plan_sha256": peak.patrol.digest(PLAN),
        "filter_sha256": prior.PIN,
        "panel_sha256": peak.PIN,
        "daily_sha256": peak.prior.verify()["source"]["daily_sha256"],
        "source": source,
        "results": results,
    }


def verify(path=None):
    need(peak.patrol.digest(OUT) == PIN)
    raw = OUT.read_bytes()
    source = replay(path) if path is not None else json.loads(raw)["source"]
    doc = package(source)
    need(peak.prior.canonical(doc) == raw)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs="?", type=Path, const=peak.patrol.CACHE)
    data = verify(parser.parse_args().replay)
    for key, result in data["results"].items():
        print(key, result["history"], result["models"]["uniform"]["100"]["minimum_n"])
