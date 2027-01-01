"""Cross hourly evidence and transport availability on frozen retail panels."""

import argparse
from collections import Counter
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_overlap_run as client

from . import catch as original
from . import catch_ceiling as ceiling
from . import catch_paths as paths
from . import catch_totals as retail
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-factor.json"
PLAN = ROOT / "research/catch-factor-plan.ko.md"
PLAN_SHA = "da0da55e44da85d0c4cee4c9bbe276abad2aecf827307e1352a036e49e046aa4"
PIN = "ad7002139b552319f341221797e4bcf54248b172d1598e9ef96d3a431c7ef9ed"
MODES = ("html", "json", "three", "four")
LINKS = ("a", "ab")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA and client.AGE == 3 * 3600)
    code = Path(__file__).read_bytes()
    token = f'PIN = "{PIN}"'.encode()
    need(code.count(token) == 1)
    return retail.sources() | {
        "baseline": original.PIN,
        "paths": paths.PIN,
        "plan": PLAN_SHA,
        "analysis": digest(code.replace(token, b'PIN = ""')),
        "client": digest(Path(client.__file__).read_bytes()),
        "schedule": digest(Path(paths.__file__).read_bytes()),
        "episodes": digest(Path(ceiling.__file__).read_bytes()),
        "changes": "Paired hypothetical hourly private reviews and unsupported crossings. No alerts or deliveries.",
    }


def index(shops, size):
    """Retain genuine episodes and count current-only crossings over unknown prices."""
    entries = []
    bad = Counter()
    for shop in shops:
        for cap, p in shop:
            need(len(p) == size)
            if max(p) <= cap:
                continue
            for start, live in ceiling.episodes(p, cap).items():
                entries.append((start, live, p, cap))
            # The maximum gap between consecutive receipts is three hours.
            # A high-to-low comparison lacks a true active entry precisely when
            # the continuous low suffix starts immediately after a missing value.
            for t in range(3, size):
                if not 0 < p[t] <= cap:
                    continue
                for last in range(max(1, t - 3), t - 1):
                    if p[last] > cap:
                        j = t - 1
                        while j > last and 0 < p[j] <= cap:
                            j -= 1
                        if not p[j]:
                            bad[last, t] += 1
    return entries, bad


def evaluate(indexed, online):
    """Only the first connected hour of an episode can yield a valid ticket.

    Later receipts compare to a known low already in the same episode, so even
    the history reader cannot cross the threshold again without a new entry.
    """
    entries, bad = indexed
    last = {}
    prior = 1
    for t in sorted(online):
        need(1 <= t - prior <= 3)
        last[t] = prior
        prior = t
    unsupported = sum(bad[previous, t] for t, previous in last.items())
    current, three, four = set(), set(), set()
    initial, short = set(), set()
    absent = disjoint = offline = 0
    for i, (entry, live, p, cap) in enumerate(entries):
        if live.isdisjoint(online):
            offline += 1
            continue
        t = min(live & online)
        prev = last[t]
        need(prev < entry <= t)
        if entry == t:
            initial.add(i)
        if len(live) == 1:
            short.add(i)
        if p[prev] > cap:
            current.add(i)
        if not p[prev]:
            absent += 1
            continue
        # A real entry supplies a contiguous suffix starting with a high.
        # Overlap with the last receipt still gates access to that evidence.
        four.add(i)
        if t - prev < 3:
            three.add(i)
        else:
            disjoint += 1
    sets = {"html": current, "json": current, "three": three, "four": four}
    result = {}
    for name, found in sets.items():
        result[name] = {
            "valid": len(found),
            "missed": len(entries) - len(found),
            "first": len(initial & found),
            "one_observation": len(short & found),
            "unsupported": unsupported if name in ("html", "json") else 0,
        }
    result.update(offline=offline, last_absent=absent, no_overlap_three=disjoint)
    return result, sets


def comparisons():
    for route in LINKS:
        for old, new in (("html", "three"), ("html", "four"), ("three", "four")):
            yield f"{route}_{old}_{new}", (route, old), (route, new)
    for mode in ("html", "three", "four"):
        yield f"{mode}_a_ab", ("a", mode), ("ab", mode)


def aggregate(shops, size=168):
    indexed = index(shops, size)
    panel = {
        "target": len(indexed[0]),
        "one_observation": sum(len(e[1]) == 1 for e in indexed[0]),
        "pairs": {},
    }
    cache = {}
    for key, common, a, b in paths.scenarios(size):
        counts = {"common": common, "paired": {}}
        seen = {}
        for route, slots in (("a", a), ("ab", a | b)):
            pattern = frozenset(slots)
            if pattern not in cache:
                cache[pattern] = evaluate(indexed, pattern)
            results, seen[route] = cache[pattern]
            costs = (size - 1) + (size - 2 - len(a) if route == "ab" else 0)
            counts[route] = results | {"attempts": len(shops) * costs}
        for label, (r1, m1), (r2, m2) in comparisons():
            left, right = seen[r1][m1], seen[r2][m2]
            counts["paired"][label] = {
                "gained": len(right - left),
                "lost": len(left - right),
            }
        # A lost four-slot review cannot be due to having fewer online
        # hours. Check that the extra receipt lacked this product's price.
        both = {1} | a | b
        for i in seen["a"]["four"] - seen["ab"]["four"]:
            _, live, p, _ = indexed[0][i]
            when = min(live & both)
            previous = max(h for h in both if h < when)
            need(previous in b - a and not p[previous])
        panel["pairs"][key] = counts
    return panel


def check(doc):
    exact(doc["sources"], sources())
    prior = original.read()["panels"]
    route = paths.read()["panels"]
    exact(sorted(doc["panels"]), sorted(prior))
    for year, panel in doc["panels"].items():
        old = prior[year]
        for k in ("meta", "target", "one_observation"):
            exact(panel[k], route[year][k])
        target = panel["target"]
        n = panel["meta"]["shops"]
        need(len(panel["pairs"]) == 80)
        previous = {}
        for key, common, a, b in paths.scenarios(168):
            w, phase, _ = key.split("_")
            row = panel["pairs"][key]
            exact(row["common"], common)
            baseline = old["results"][f"loss{w}_{phase}"]["hourly"]
            for k in ("valid", "unsupported"):
                exact(row["a"]["html"][k], baseline[k])
            for link, arm in (("a", "twice"), ("ab", "long_fallback")):
                counts = row[link]
                pattern = frozenset(a if link == "a" else a | b)
                evidence = {k: v for k, v in counts.items() if k != "attempts"}
                exact(evidence, previous.setdefault(pattern, evidence))
                bound = route[year]["pairs"][key][arm]
                exact(
                    counts["attempts"],
                    n * (167 + (166 - len(a) if link == "ab" else 0)),
                )
                exact(counts["html"], counts["json"])
                need(
                    counts["html"]["first"]
                    <= counts["four"]["first"]
                    <= bound["immediate"]
                )
                exact(counts["offline"], target - bound["valid"])
                need(counts["last_absent"] >= 0 and counts["no_overlap_three"] >= 0)
                exact(
                    counts["four"]["missed"], counts["offline"] + counts["last_absent"]
                )
                exact(
                    counts["three"]["missed"],
                    counts["four"]["missed"] + counts["no_overlap_three"],
                )
                for m in MODES:
                    score = counts[m]
                    need(0 <= score["first"] <= score["valid"] <= bound["valid"])
                    need(
                        0
                        <= score["one_observation"]
                        <= min(score["first"], panel["one_observation"])
                    )
                    exact(score["missed"], target - score["valid"])
                    need(score["unsupported"] >= 0)
                    if m in ("three", "four"):
                        exact(score["unsupported"], 0)
                if w == "1" or (link == "ab" and common < 2):
                    exact(counts["three"], counts["four"])
                if link == "ab" and not common:
                    for m in MODES:
                        exact(
                            counts[m],
                            {
                                "valid": target,
                                "first": target,
                                "one_observation": panel["one_observation"],
                                "unsupported": 0,
                                "missed": 0,
                            },
                        )
            for label, (r1, m1), (r2, m2) in comparisons():
                before, after = row[r1][m1]["valid"], row[r2][m2]["valid"]
                pair = row["paired"][label]
                need(0 <= pair["gained"] <= min(target - before, after))
                need(0 <= pair["lost"] <= min(target - after, before))
                exact(after - before, pair["gained"] - pair["lost"])
                if r1 == r2 and m2 == "four":
                    exact(pair["lost"], 0)
                if r1 != r2 and common == int(w):
                    exact(pair, {"gained": 0, "lost": 0})
            need(row["paired"]["four_a_ab"]["lost"] <= row["ab"]["last_absent"])


def collect(panels=None):
    result = {"sources": sources(), "panels": {}}
    for year in retail.MEMBERS:
        meta, shops = panels[year] if panels is not None else retail.load(year)
        result["panels"][str(year)] = {"meta": meta, **aggregate(shops)}
    check(result)
    return result


def read():
    doc = ceiling._read(FILE, PIN)
    check(doc)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(collect(), doc)
    for year, panel in doc["panels"].items():
        for width in ("1", "2"):
            rows = [
                row for k, row in panel["pairs"].items() if k.startswith(width + "_")
            ]
            for link in LINKS:
                print(
                    year,
                    width,
                    link,
                    len(rows),
                    panel["target"],
                    {m: sum(r[link][m]["valid"] for r in rows) for m in MODES},
                )
