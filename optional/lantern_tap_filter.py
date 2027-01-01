"""Evaluate pre-publication filtering over all possible past enrollment prices."""

import argparse
import json
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from . import lantern_peak_pair as pair

peak = pair.peak
OUT = pair.OUT.with_name("lantern-tap-filter.json")
PLAN = peak.PLAN.with_name("lantern-tap-filter-plan.ko.md")
PIN = "7d6bcc7c1050c9c73ac7f7392e2a5abb42a705169db4da5e8bab77b8558bbde8"
MENUS = {"five": (5,), "three": (1, 5, 10), "four": (0, 1, 5, 10)}
require = pair.require


def relevant(history, after, rates):
    """Each inverse interval describes possible public registration prices."""
    require(
        1 <= len(history) <= 21
        and all(type(v) is int and v > 0 for v in [*history, after])
    )
    require(rates and all(type(c) is int and 0 <= c < 100 for c in rates))
    before = history[-1]
    if after >= before:
        return False
    for rate in rates:
        factor = 100 - rate
        lower = (100 * after + factor - 1) // factor
        stop = (100 * before + factor - 1) // factor
        if any(lower <= p < stop for p in history):
            return True
    return False


def totals(values):
    counts = Counter(tracks=1, days=len(values) - 1)
    caps = {
        "target": values[0] * 95 // 100,
        "three_pct": values[0] * 97 // 100,
        "one_cent": values[0] - 1,
    }
    for i, (old, new) in enumerate(pairwise(values), 1):
        counts["changed"] += int(old != new)
        if new >= old:
            continue
        counts["drops"] += 1
        for name, cap in caps.items():
            counts[name] += int(new <= cap < old)
        for key, rates in MENUS.items():
            # Control: compare every earlier start day and each advertised
            # rate by integer cross multiplication, without the inverse map.
            matches = sum(
                100 * new <= v * (100 - c) < 100 * old
                for v in values[:i]
                for c in rates
            )
            send = relevant(values[:i], new, rates)
            require(send == bool(matches))
            counts[key + "_signals"] += int(send)
            counts[key + "_crossings"] += matches
            for name, cap in caps.items():
                counts[key + "_" + name] += int(send and new <= cap < old)
    return counts


def analyze(rows, run):
    start, end = map(peak.prior.day_number, peak.patrol.WINDOWS[int(run)])
    out = Counter()
    for _, days in peak.prior.products(rows):
        tracks = defaultdict(dict)
        for date, (_, offers, _) in days.items():
            if start <= date <= end:
                for who, r in offers.items():
                    if not isinstance(r, str):
                        tracks[who][date] = r
        for track in tracks.values():
            start_day = min(track)
            dates = range(start_day, start_day + 22)
            if all(
                day in track and track[day][2:] == track[start_day][2:] for day in dates
            ):
                out.update(totals([sum(track[day][:2]) for day in dates]))
    return dict(out)


def replay(path):
    with patch.object(pair, "analyze", analyze):
        return pair.replay(path)


def package(source):
    ref = pair.verify()
    require(set(source) == {"1", "2"})
    for key, c in source.items():
        sample = ref["results"][key]["5"]
        require(all(type(v) is int and v >= 0 for v in c.values()))
        require(c["tracks"] == sample["tracks"] and c["days"] == c["tracks"] * 21)
        require(c["drops"] == sample["drops"] and c["target"] == sample["entries"])
        require(c["drops"] <= c["changed"] <= c["days"])
        for name in ("target", "one_cent", "three_pct", "signals"):
            require(
                c["five_" + name]
                <= c["three_" + name]
                <= c["four_" + name]
                <= (c["drops"] if name == "signals" else c[name])
            )
        for title in MENUS:
            require(
                c[title + "_target"]
                == c["target"]
                <= c[title + "_signals"]
                <= c[title + "_crossings"]
            )
    return {
        "results": source,
        "source_sha256": pair.PIN,
        "plan_sha256": peak.patrol.digest(PLAN),
        "credit": peak.patrol.CREDIT,
    }


def verify(path=None):
    data = OUT.read_bytes()
    require(peak.patrol.digest(OUT) == PIN)
    doc = json.loads(data)
    source = replay(path) if path else doc["results"]
    require(peak.prior.canonical(package(source)) == data)
    return doc


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay", nargs="?", type=Path, const=peak.patrol.CACHE)
    args = p.parse_args()
    print(verify(args.replay)["results"])
