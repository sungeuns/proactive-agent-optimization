"""Time equivalent candidate selection on two local, previously observed archives."""

import argparse
import hashlib
import itertools
import json
import random
import sys
import time
from collections import Counter
from statistics import median

from . import catch_renew_holdout as h

PLAN = h.PLAN.with_name("catch-renew-cost-plan.ko.md")
FILE = h.FILE.with_name("catch-renew-cost.json")
PIN = "5cb2f24713b08efd927dbcf8110eb44e666bb06be54291c7bd31e82f3069c835"
RESULT = "38bf13ab84a4438b35263d50cc59291dccaa13e532768c30ce9a2cf3fbef6f60"
SIZES = (1, 10, 100)
METHODS = ("scan", "eager", "lazy")
ORDERS = tuple(itertools.permutations(METHODS))
check = h.check


def measure(fn, *args):
    start = time.perf_counter_ns()
    cpu = time.process_time_ns()
    value = fn(*args)
    used = time.process_time_ns() - cpu
    return value, [time.perf_counter_ns() - start, used]


def lists(panel, pairs):
    # Market and registration index determine the sampling seed. Never use a later price.
    groups = {}
    for a in sorted({a for a, b, q in pairs}):
        for market in range(len(h.cal.MARKETS)):
            pool = sorted(k for k, v in panel.items() if k % 8 == market and v[a] > 0)
            rng = random.Random(20261229 + 8 * a + market)
            groups[a, market] = [
                rng.sample(pool, min(len(pool), 100)) for _ in range(max(SIZES))
            ]
    return groups


def prepare(panel, pairs, groups, n):
    ordered = []
    for market in range(len(h.cal.MARKETS)):
        for a, b, _ in pairs:
            for watched in groups[a, market][:n]:
                prices = sorted((panel[k][b], k) for k in watched if panel[k][b] > 0)
                ordered.append((a, b, prices))
    return ordered


def previous(values, b, after):
    for j in range(b - 1, after, -1):
        if values[j] <= 0:
            return j
    return 0


def construct(panel, ends):
    # No private cutoff is used. Zero is the sentinel before every legal range.
    return {
        b: {k: previous(v, b, 0) for k, v in panel.items() if v[b] > 0} for b in ends
    }


def select(panel, ordered, ends, method):
    check(method in METHODS)
    if method == "eager":
        tables, built = measure(construct, panel, ends)
    else:
        tables = {b: {} if method == "lazy" else None for b in ends}
        built = [0, 0]
    result = []
    for a, b, prices in ordered:
        table = tables[b]
        selected = []
        for price, k in prices:
            values = panel[k]
            if table is None:
                pos = previous(values, b, a)
            else:
                pos = table.get(k)
                if pos is None:
                    pos = table[k] = previous(values, b, 0)
            if pos > a and -values[pos] > price:
                selected.append(k)
                if len(selected) == 4:
                    break
        result.append(selected)
    return result, built


def audit(panel, ordered, selected, groups, n):
    """Check decisions independently in time order. Publish counts only."""
    counts = Counter(
        registered=sum(len(rows) for value in groups.values() for rows in value[:n])
    )
    ranks = []
    touched = set()
    for (a, b, prices), actual in zip(ordered, selected, strict=True):
        counts["lists"] += 1
        counts["active"] += len(prices)
        want = []
        positions = []
        for rank, (_, key) in enumerate(prices):
            counts["examined"] += 1
            touched.add((b, key))
            path = panel[key]
            if h.seller(path, a, b):
                status = h.label(path, a, b)
                check(status in ("hit", "unknown"))
                counts[status] += 1
                want.append(key)
                positions.append(rank)
                if len(want) == 4:
                    break
        check(actual == want)
        ranks.append(positions)
        counts["chosen"] += len(actual)
        counts["short"] += len(actual) < 4
    return {
        k: counts[k]
        for k in (
            "registered",
            "lists",
            "active",
            "examined",
            "chosen",
            "hit",
            "unknown",
            "short",
        )
    } | {
        "cached": len(touched),
        "rank_digest": hashlib.sha256(h.encode(ranks)).hexdigest(),
    }


def bench(panel, pairs):
    groups = lists(panel, pairs)
    ends = sorted({b for a, b, q in pairs})
    cells = {}
    for n in SIZES:
        samples = []
        reference = None
        for order in ORDERS:
            ordered, prep = measure(prepare, panel, pairs, groups, n)
            row = {"filter": prep}
            for method in order:
                (picked, build), duration = measure(
                    select, panel, ordered, ends, method
                )
                row[method] = duration
                if method == "eager":
                    row["build"] = build
                if reference is None:
                    reference = picked
                check(picked == reference)
            samples.append(row)
        cells[str(n)] = {
            "counts": audit(panel, ordered, reference, groups, n),
            "samples": samples,
        }
    return {
        "eager_entries": sum(v[b] > 0 for v in panel.values() for b in ends),
        "cells": cells,
    }


def replay():
    h.verify()
    check(h.cal.digest(PLAN) == PIN)
    output = {}
    for name, lab in h.PANEL.items():
        (panel, pairs, counts), read = measure(h.load_panel, lab)
        output[name] = {"input_ns": read, "audit": counts, **bench(panel, pairs)}
        del panel
    return {"plan": PIN, "python": list(sys.version_info[:3]), "archives": output}


def validate_times(pair):
    check(
        type(pair) is list
        and len(pair) == 2
        and all(type(x) is int and x > 0 for x in pair)
    )


def summarize(samples):
    check(type(samples) is list and len(samples) == len(ORDERS))
    for row in samples:
        check(set(row) == {"filter", "build", *METHODS})
        for timing in row.values():
            validate_times(timing)
        check(all(x <= y for x, y in zip(row["build"], row["eager"], strict=True)))
    out = {}
    for i, clock in enumerate(("elapsed", "cpu")):
        stats = {}
        for method in METHODS:
            values = [r["filter"][i] + r[method][i] for r in samples]
            stats[method] = [min(values), median(values), max(values)]
        for part in ("filter", "build"):
            stats[part] = median(r[part][i] for r in samples)
        out[clock] = stats
    return out


def registration(lab):
    data = json.loads(lab.FILE.read_bytes())
    sizes = {}
    for region, rows in data["regions"].items():
        for (a, _), row in zip(h.cal.PAIRS, rows, strict=True):
            count = min(100, row["enrolled"])
            check(sizes.setdefault((region, a), count) == count)
    return sum(sizes.values())


def report(doc):
    h.verify()
    check(
        doc.keys() == {"plan", "python", "archives"}
        and doc["plan"] == h.cal.digest(PLAN) == PIN
    )
    check(
        len(doc["python"]) == 3
        and all(type(v) is int and v >= 0 for v in doc["python"])
    )
    check(doc["archives"].keys() == h.PANEL.keys())
    evidence = json.loads(h.FILE.read_bytes())
    result = {}
    for name, lab in h.PANEL.items():
        data = doc["archives"][name]
        check(data.keys() == {"input_ns", "audit", "eager_entries", "cells"})
        validate_times(data["input_ns"])
        check(h.encode(data["audit"]) == h.encode(evidence["panels"][name]["audit"]))
        entries = data["eager_entries"]
        check(type(entries) is int and 0 < entries <= data["audit"]["rows"])
        check(data["cells"].keys() == {str(n) for n in SIZES})
        totals = {}
        prior = Counter()
        pool = registration(lab)
        for n in SIZES:
            cell = data["cells"][str(n)]
            check(cell.keys() == {"counts", "samples"})
            c = cell["counts"]
            check(
                set(c)
                == {
                    "rank_digest",
                    "hit",
                    "unknown",
                    "registered",
                    "lists",
                    "active",
                    "examined",
                    "chosen",
                    "short",
                    "cached",
                }
            )
            for key, value in c.items():
                if key == "rank_digest":
                    check(len(value) == 64 and bytes.fromhex(value).hex() == value)
                else:
                    check(type(value) is int and prior[key] <= value)
                    prior[key] = value
            check(c["registered"] == pool * n and c["lists"] == 120 * n)
            check(
                c["active"] <= 100 * c["lists"]
                and c["active"] >= c["examined"] >= c["chosen"]
            )
            check(c["cached"] <= min(entries, c["examined"]))
            check(c["hit"] + c["unknown"] == c["chosen"])
            check(c["short"] <= c["lists"])
            check(
                4 * (c["lists"] - c["short"])
                <= c["chosen"]
                <= 4 * c["lists"] - c["short"]
            )
            totals[str(n)] = summarize(cell["samples"])
        result[name] = {"input_ns": data["input_ns"], "times_ns": totals}
    return result


def verify():
    check(h.cal.digest(FILE) == RESULT)
    doc = json.loads(FILE.read_bytes())
    return doc, report(doc)


def compare(prior, repeat):
    stats = report(repeat)
    for key in h.PANEL:
        a = prior["archives"][key]
        b = repeat["archives"][key]
        check(a["eager_entries"] == b["eager_entries"])
        for tag in a["cells"]:
            check(
                h.encode(a["cells"][tag]["counts"])
                == h.encode(b["cells"][tag]["counts"])
            )
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Repeat local CPU measurements and compare the full decision fingerprints.",
    )
    args = parser.parse_args()
    original, output = verify()
    if args.replay:
        output = compare(original, replay())
    print(json.dumps(output, sort_keys=True))
