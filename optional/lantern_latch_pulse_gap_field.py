"""French diesel notices. Distinguish observed re-entry from proof of its start."""

import argparse
import hashlib
import json
from bisect import bisect_right
from xml.etree import ElementTree
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import lantern_latch_pulse_continuous_field as base
from . import station_history as source

STEM = "lantern-latch-pulse-gap"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "c00067975d22aee5bc0339ccafa599995dd77fb5b2c2569a33029db1e8ad8b38"
PIN = "d28ce9a57a2f089e286d86f6ba79297c2ae5219390ad0fc9a5248184a426c81e"
PANELS = {
    "2023": "940c1439c1f50fbc606fa31732d65db7a7edc670eca35de280c6e184a0031d0c",
    "2024": "8849cbd5403f78d093c7092966414cc07ed61fec90f4bc896eeb46185044c347",
}
CREDIT = {
    "author": base.CREDIT["author"],
    "source": base.CREDIT["source"],
    "license": base.CREDIT["license"],
    "archives": {
        y: {"url": "https://donnees.roulez-eco.fr/opendata/annee/" + y, "sha256": sha}
        for y, sha in PANELS.items()
    },
    "changes": "Selected uninterrupted French diesel histories. Simulated price limits and timed returns. Aggregate observations only, no real promotion or alert data.",
}
DAYS = (1, 3, 7, 14, 28)
ARMS = ("latest", "prior", "midpoint", "maximum", "private", "full")
SUPPORT = (
    "stations",
    "automatic",
    "invalid",
    "diesel",
    "source_updates",
    "no_fresh_start",
    "interrupted",
    "selected",
)
COUNTS = (
    "visits",
    "stale",
    "no_update",
    "episodes",
    "unreachable",
    "reachable",
    "both_inside",
    "reentries",
    "same",
    "same_no_update",
    "same_true",
    "same_false_updated",
    "different",
    "different_true",
    "different_false",
)
FIELDS = (
    "found",
    "exact_proof",
    "unproven",
    "avoidable",
    "missed",
    "reentries",
    "same_true",
    "wrong",
    "duplicates",
    "extra_rows",
)


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in ARMS}
    }


def infer(kind, cap, p, x, t, y, record):
    """Return (candidate, proven first in-cap update ordinal or None).

    A record is (ordinal, total). For the private response, absence certifies
    there was no higher-than-cap price in the complete open interval (p,t).
    A known ordinal does not identify the wall time of the following update.
    """
    if y > cap or t == p:
        return False, None
    high = p if x > cap else None
    if record is not None:
        i, v = record
        if v > cap:
            high = i
    if high is None:
        return False, None
    proven = high == t - 1 or kind == "private"
    if record is not None:
        i, v = record
        # With ordinary samples every later interior update must be accounted
        # for. A maximum certifies low interiors or the last tie one unit up.
        proven |= high == p and i == p + 1 == t - 1
        proven |= kind == "maximum" and v <= cap + 1
    return True, high + 1 if proven else None


def score(out, times, prices, cap, first, last, interval):
    """Each visit observes the last quote at or before its scheduled wall time."""
    p = bisect_right(times, first) - 1
    require(p >= 0 and len(times) == len(prices))
    arms = out["arms"]
    for visit in range(first + interval, last + 1, interval):
        t = bisect_right(times, visit, p) - 1
        x, y = prices[p], prices[t]
        inside = max(x, y) <= cap
        same = inside and x == y
        out["visits"] += 1
        out["stale"] += visit - times[t] > source.WEEK
        out["both_inside"] += inside
        out["same"] += same
        if t == p:
            out["no_update"] += 1
            out["same_no_update"] += same
            continue
        starts = 0
        origin = None
        peak = private = None
        for i in range(p + 1, t + 1):
            price = prices[i]
            if price <= cap < prices[i - 1]:
                starts += 1
                origin = i
            if i < t:
                if peak is None or price >= peak[1]:
                    peak = i, price
                if price > cap:
                    private = i, price
        if y > cap:
            origin = None
        active = origin is not None
        out["episodes"] += starts
        out["reachable"] += active
        out["unreachable"] += starts - active
        out["reentries"] += inside and active
        out["same_true"] += same and active
        out["same_false_updated"] += same and not active
        if inside and not same:
            out["different"] += 1
            out["different_true"] += active
            out["different_false"] += not active
        mid = bisect_right(times, visit - interval // 2, p, t + 1) - 1
        prior = (t - 1, prices[t - 1]) if t > p + 1 else None
        midpoint = (mid, prices[mid]) if p < mid < t else None
        arms["full"]["extra_rows"] += t - p - 1
        for kind, record in (
            ("prior", prior),
            ("midpoint", midpoint),
            ("maximum", peak),
            ("private", private),
        ):
            arms[kind]["extra_rows"] += record is not None
        if y <= cap:
            for kind, record in (
                ("latest", None),
                ("prior", prior),
                ("midpoint", midpoint),
                ("maximum", peak),
                ("private", private),
                ("full", None),
            ):
                found, proof = (
                    (active, origin)
                    if kind == "full"
                    else infer(kind, cap, p, x, t, y, record)
                )
                row = arms[kind]
                row["avoidable"] += active and not found
                if found:
                    row["found"] += 1
                    row["exact_proof"] += proof is not None
                    row["unproven"] += proof is None
                    row["reentries"] += inside
                    row["same_true"] += same
                    row["wrong"] += not active or proof not in (None, origin)
                    # Previous visits can only have reported starts <= p.
                    row["duplicates"] += active and origin <= p
        p = t
    for row in arms.values():
        row["missed"] = out["episodes"] - row["found"]


def histories(year, expected, support):
    path = source.ARCHIVE.with_name(year + ".zip")
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == expected)
    # Translate a constant number of wall-clock seconds to reuse the exact
    # Apr 7 / Apr 14 / Sep 29 boundaries of the original station selector.
    offset = base.ENROLL - source.instant(year + "-04-07T00:00:00")
    ids = set()
    with ZipFile(path) as z, z.open(f"PrixCarburants_annuel_{year}.xml") as raw:
        for _, station in ElementTree.iterparse(raw):
            if station.tag != "pdv":
                continue
            key = station.attrib["id"]
            require(key not in ids)
            ids.add(key)
            support["stations"] += 1
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                support["automatic"] += 1
                try:
                    trace = source.trace(station)
                except ValueError:
                    support["invalid"] += 1
                    trace = None
                if trace:
                    ticks, changes, amounts = trace
                    normalized = (
                        [t + offset for t in ticks],
                        [t + offset for t in changes],
                        amounts,
                    )
                    selection = base.select(normalized, support)
                    if selection:
                        support["selected"] += 1
                        yield selection
            station.clear()


def year_panel(year):
    support = dict.fromkeys(SUPPORT, 0)
    days = {str(d): blank() for d in DAYS}
    for times, prices in histories(year, PANELS[year], support):
        for d in DAYS:
            score(
                days[str(d)],
                times,
                prices,
                prices[0] - 20,
                base.START,
                base.END,
                d * source.DAY,
            )
    return {"support": support, "days": days}


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    panels = {year: year_panel(year) for year in PANELS}
    doc = {"credit": CREDIT, "plan": PLAN_SHA, "panels": panels}
    check(doc)
    return doc


def totals(doc, days=7, keys=tuple(PANELS)):
    result = blank()
    for year in keys:
        row = doc["panels"][year]["days"][str(days)]
        for k in COUNTS:
            result[k] += row[k]
        for arm, stats in row["arms"].items():
            for k, v in stats.items():
                result["arms"][arm][k] += v
    return result


def check(doc):
    require(set(doc) == {"credit", "plan", "panels"} and doc["credit"] == CREDIT)
    require(
        hashlib.sha256(PLAN.read_bytes()).hexdigest() == doc["plan"] == PLAN_SHA
        and doc["panels"].keys() == PANELS.keys()
    )
    for panel in doc["panels"].values():
        stats = panel["support"]
        base.counts(stats, SUPPORT)
        require(
            stats["stations"]
            >= stats["automatic"]
            >= stats["diesel"] + stats["invalid"]
        )
        require(
            stats["diesel"]
            == stats["selected"] + stats["interrupted"] + stats["no_fresh_start"]
        )
        require(stats["selected"] > 0 and panel["days"].keys() == set(map(str, DAYS)))
        for key, row in panel["days"].items():
            require(row.keys() == blank().keys())
            base.counts({k: row[k] for k in COUNTS}, COUNTS)
            require(row["visits"] == stats["selected"] * (168 // int(key)))
            require(
                row["episodes"]
                == panel["days"]["7"]["episodes"]
                == row["reachable"] + row["unreachable"]
            )
            require(
                row["same"]
                == row["same_no_update"] + row["same_true"] + row["same_false_updated"]
            )
            require(row["different"] == row["different_true"] + row["different_false"])
            require(
                row["both_inside"] == row["same"] + row["different"] <= row["visits"]
            )
            require(
                row["reentries"]
                == row["same_true"] + row["different_true"]
                <= row["reachable"]
            )
            require(
                row["same_no_update"]
                <= row["no_update"]
                <= row["visits"] - row["reachable"]
            )
            require(row["stale"] <= row["visits"])
            arms = row["arms"]
            require(arms.keys() == set(ARMS))
            for name, a in arms.items():
                base.counts(a, FIELDS)
                require(
                    a["found"]
                    == a["exact_proof"] + a["unproven"]
                    == row["reachable"] - a["avoidable"]
                )
                require(
                    a["missed"] == row["episodes"] - a["found"]
                    and a["wrong"] == a["duplicates"] == 0
                )
                require(a["same_true"] <= a["reentries"] <= row["reentries"])
                require(
                    a["found"] - a["reentries"] == row["reachable"] - row["reentries"]
                )
                if name in ("maximum", "private", "full"):
                    require(a["avoidable"] == 0 and a["same_true"] == row["same_true"])
                if name in ("private", "full"):
                    require(a["unproven"] == 0)
            require(arms["latest"]["extra_rows"] == arms["latest"]["reentries"] == 0)
            require(
                arms["prior"]["extra_rows"]
                == arms["maximum"]["extra_rows"]
                <= arms["full"]["extra_rows"]
            )
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and base.canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    stored = read()
    if parser.parse_args().replay:
        require(measure() == stored)
    print(json.dumps(totals(stored), sort_keys=True))
