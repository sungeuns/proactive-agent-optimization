"""Post-hoc cost of building a current-price map before filtering watches."""

import argparse
import json
import sys
from statistics import median

from . import catch_renew_cost as cost

h, check = cost.h, cost.check
PLAN = cost.PLAN.with_name("catch-renew-order-plan.ko.md")
FILE = cost.FILE.with_name("catch-renew-order.json")
METHODS = ("paths", "map")


def mapped(panel, pairs, groups, n, ends):
    offer = {b: {k: v[b] for k, v in panel.items() if v[b] > 0} for b in ends}
    ordered = []
    for market in range(len(h.cal.MARKETS)):
        for a, b, _ in pairs:
            prices = offer[b]
            for watch in groups[a, market][:n]:
                ordered.append(
                    (a, b, sorted((prices[k], k) for k in watch if k in prices))
                )
    return ordered


def execute(panel, pairs, groups, n, ends, method):
    check(method in METHODS)
    ordered = (
        cost.prepare(panel, pairs, groups, n)
        if method == "paths"
        else mapped(panel, pairs, groups, n, ends)
    )
    return cost.select(panel, ordered, ends, "lazy")[0]


def bench(panel, pairs, first):
    groups = cost.lists(panel, pairs)
    ends = sorted({b for a, b, q in pairs})
    cells = {}
    for n in cost.SIZES:
        ordered = cost.prepare(panel, pairs, groups, n)
        check(ordered == mapped(panel, pairs, groups, n, ends))
        oracle = cost.select(panel, ordered, ends, "scan")[0]
        counts = cost.audit(panel, ordered, oracle, groups, n)
        check(counts == first["cells"][str(n)]["counts"])
        del ordered
        trials = []
        for i in range(6):
            sample = {}
            for method in METHODS if i % 2 == 0 else METHODS[::-1]:
                selected, sample[method] = cost.measure(
                    execute, panel, pairs, groups, n, ends, method
                )
                check(selected == oracle)
            trials.append(sample)
        cells[str(n)] = {"counts": counts, "trials": trials}
    return cells


def replay():
    first, _ = cost.verify()
    archives = {}
    for name, lab in h.PANEL.items():
        (panel, pairs, audit), elapsed = cost.measure(h.load_panel, lab)
        prior = first["archives"][name]
        check(audit == prior["audit"])
        cells = bench(panel, pairs, prior)
        archives[name] = {"input_ns": elapsed, "cells": cells}
        del panel
    return {
        "plan": h.cal.digest(PLAN),
        "base": cost.RESULT,
        "python": list(sys.version_info[:3]),
        "archives": archives,
    }


PIN = "461f0bfe78eabd285ac0828475227ddcd25a3472a1db330ca1aed0e12e5045eb"
RESULT = "dc6e9bb389e200a04a3322e75fff9aa27f60b826e59542a1646007908711a22a"


def report(doc):
    first, _ = cost.verify()
    check(set(doc) == {"base", "plan", "python", "archives"})
    check(doc["base"] == cost.RESULT and doc["plan"] == h.cal.digest(PLAN) == PIN)
    check(
        len(doc["python"]) == 3
        and all(type(v) is int and v >= 0 for v in doc["python"])
    )
    check(doc["archives"].keys() == h.PANEL.keys())
    result = {}
    for name, archive in doc["archives"].items():
        check(set(archive) == {"cells", "input_ns"})
        cost.validate_times(archive["input_ns"])
        prior = first["archives"][name]["cells"]
        check(archive["cells"].keys() == prior.keys())
        summary = {}
        for n, cell in archive["cells"].items():
            check(set(cell) == {"trials", "counts"})
            check(h.encode(cell["counts"]) == h.encode(prior[n]["counts"]))
            trials = cell["trials"]
            check(len(trials) == 6)
            for row in trials:
                check(row.keys() == set(METHODS))
                for pair in row.values():
                    cost.validate_times(pair)
            summary[n] = {
                m: [median(r[m][i] for r in trials) for i in (0, 1)] for m in METHODS
            }
        result[name] = {"input_ns": archive["input_ns"], "median_ns": summary}
    return result


def verify():
    check(h.cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    out = verify()
    if args.replay:
        out = report(replay())
    print(json.dumps(out, sort_keys=True))
