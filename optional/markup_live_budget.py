"""Post-hoc selection only. Change the check allowance on the recorded offers."""

import argparse
import json
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product

from . import markup_live as live

OUT = live.OUT.with_name("markup-live-budget.json")
RULES = ("plain", "wait", "unit", "rate", "shipping", "terms", "lag", "amount")
# The trial assigned different budgets. Keep every original decision as a control.
MEASURED = {
    "plain": ("plain", 1),
    "native": ("plain", 1),
    "rate": ("rate", 1),
    "text": ("rate", 1),
    "retry": ("plain", 2),
    "unit": ("unit", 2),
    "shipping": ("shipping", 2),
    "terms": ("terms", 2),
    "lag": ("lag", 2),
}


def disclosure(phases, step, rule):
    p = phases[step]
    if rule == "amount":
        return p["probe"]["shipping"] + p["probe"]["fee"]
    if rule == "rate":
        return p["probe"]["shipping"]
    if rule == "shipping":
        return p["version"]
    if rule == "terms":
        return p["allVersion"]
    if rule == "lag":
        return phases[max(0, step - 1)]["allVersion"]
    return None


def estimate(rule, label, initial, gap):
    if rule in ("rate", "amount"):
        return label
    if rule in ("shipping", "terms", "lag") and label == initial:
        return gap
    return 0


def replay(phases, rule, budget):
    live.need(rule in RULES and budget in (1, 2))
    start = phases[0]["probe"]
    initial = disclosure(phases, 0, rule)
    gap = start["total"] - start["unit"]
    checks = []
    failure = None
    hit = None
    for step in (1, 2):
        unit = phases[step]["probe"]["unit"]
        label = disclosure(phases, step, rule)
        if rule == "wait" and step == 1:
            continue
        if rule in ("unit", "shipping", "terms", "lag") and failure == (unit, label):
            continue
        if unit + estimate(rule, label, initial, gap) > live.LIMIT:
            continue
        checks.append(step)
        if phases[step]["probe"]["total"] <= live.LIMIT:
            hit = step
            break
        if len(checks) == budget:
            break
        failure = (unit, label)
    return checks, hit


def at_first(phases):
    return next(i for i in (1, 2) if phases[i]["probe"]["total"] <= live.LIMIT)


def one_check(traces, rule):
    """Enumerate all first-read choices upstream of a single cart check.

    Group histories only by the enrollment and first observation. Equality is
    the only information an opaque label provides. A check at the last read
    after abstention is weakly optimal when the goal counts hits alone.
    """
    groups = defaultdict(list)
    for phases in traces:
        reg = phases[0]["probe"]
        a, b = (disclosure(phases, i, rule) for i in (0, 1))
        clue = (a, b) if rule in ("rate", "amount") else (a == b,)
        key = (reg["unit"], reg["total"], phases[1]["probe"]["unit"], clue)
        groups[key].append(phases)
    scores = set()
    for actions in product((1, 2), repeat=len(groups)):
        found = timely = 0
        for step, group in zip(actions, groups.values(), strict=True):
            for p in group:
                found += int(p[step]["probe"]["total"] <= live.LIMIT)
                timely += int(step == at_first(p))
        scores.add((found, timely))
    return {
        "groups": len(groups),
        "strategies": 2 ** len(groups),
        "max_hits": max(x for x, _ in scores),
        "max_first_hit": max(y for _, y in scores),
        "attainable": [list(pair) for pair in sorted(scores)],
    }


def score(traces):
    out = {}
    for cap in (1, 2):
        table = {}
        for rule in RULES:
            results = Counter(checks=0, hits=0, first_hit=0)
            for p in traces:
                used, hit = replay(p, rule, cap)
                results.update(
                    checks=len(used),
                    hits=int(hit is not None),
                    first_hit=int(hit == at_first(p)),
                )
            table[rule] = dict(results)
        out[str(cap)] = table
    return {
        "watches": len(traces),
        "budgets": out,
        "one_check": {
            k: one_check(traces, k)
            for k in ("plain", "rate", "shipping", "terms", "lag", "amount")
        },
    }


def report():
    evidence = {}
    common = None
    for run in live.RUNS:
        raw = live.measured(run).read_bytes()
        data = live.parse(raw)
        live.audit(run, data)
        evidence[run] = sha256(raw).hexdigest()
        traces = [c["phases"] for c in data["cases"] if c["name"] in live.PRIMARY]
        for phases in traces:
            for method, (rule, budget) in MEASURED.items():
                expected, _ = replay(phases, rule, budget)
                # Match every measured decision up to the first eligible
                # check. Late display after a failed delivery is a separate issue.
                actual = [i for i in (1, 2) if method in phases[i]["carts"]]
                live.need(actual[: len(expected)] == expected)
                if len(actual) > len(expected):
                    live.need(
                        expected
                        and phases[expected[-1]]["probe"]["total"] <= live.LIMIT
                        and method not in phases[expected[-1]]["rows"]
                    )
        result = score(traces)
        if common is not None:
            live.exact(common, result)
        common = result
    return {
        "scope": "Post-hoc checkout selection, no delivery model. Each repeated schedule counted once.",
        "measured_sha256": evidence,
        **common,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = report()
    if args.write:
        OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    live.exact(live.parse(OUT.read_bytes()), result)
    print("Matched cart budgets checked against both trials")


if __name__ == "__main__":
    main()
