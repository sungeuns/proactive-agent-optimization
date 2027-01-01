"""Rotate missing and delayed messages over recorded current-origin responses."""

import json
from collections import Counter
from itertools import permutations

from pao.core import require
from tools.variants import select

from .fresh_reader import DURATION, OUT, cart_truth, date, pages, sha, validate
from .variant_panel import approval

REPORT = OUT.with_name("fresh-reader-replay.json")
PLANS = ("newer", "any", "candidate", "gap", "fixed0", "fixed1", "fixed2", "every")


def observe(data):
    docs = validate(data)
    elements = next(
        p
        for p in data["panels"]
        if p["lane"] == "origin" and p["lag"] == 1 and p["fmt"] == "html"
    )
    by_hash = {sha(page): doc for page, doc in zip(pages()["html"], docs, strict=True)}
    return [by_hash[row["seen"]["sha256"]] for row in elements["rows"]]


def signal(t, missing, late, repeated):
    i, pos = divmod(t, 3)
    rev = i + 1
    if rev != missing and pos == int(rev == late):
        return rev
    if repeated and rev > 1 and pos == 1 + int(rev == 6):
        return i
    return 0


def schedule(plan, missing, late, repeated, raw, candidates, truth):
    last = None
    count = Counter()
    issues = set()
    for t, doc in enumerate(raw):
        msg = signal(t, missing, late, repeated)
        available = raw[last]["revision"] if last is not None else 0
        chosen = candidates[available, t]
        check = (
            last is None
            or plan == "every"
            or (plan.startswith("fixed") and t % 3 == int(plan[-1]))
            or (plan == "any" and msg > 0)
            or (plan in ("newer", "candidate", "gap") and msg > available)
            or (plan == "candidate" and bool(chosen))
            or (plan == "gap" and t - last >= 2)
        )
        if check:
            last = t
            available = doc["revision"]
            chosen = candidates[available, t]
            count["requests"] += 1
        i = t // 3
        match = truth[i] if t % 3 < DURATION[i] else []
        if match and match[0] == chosen:
            count["best"] += 1
            issues.add(i + 1)
        count["wasted"] += int(bool(chosen) and chosen not in match)
        count["withdrawn"] += int(bool(chosen) and DURATION[i] == 0)
    return dict(count, issues=len(issues))


def evaluate():
    snapshots = observe(json.loads(OUT.read_bytes()))
    truth = cart_truth()
    local = approval(("normal",), 1896926400)
    # Values queried only at the last observed revision and current clock.
    choices = {(0, t): None for t in range(36)}
    for t in range(36):
        for d in snapshots[::3]:
            choices[d["revision"], t] = select(local, d, date(t)).get("sku")
    report = {}
    for repeated in (False, True):
        cases = []
        for missing, late in permutations(range(2, 13), 2):
            by = {
                plan: schedule(plan, missing, late, repeated, snapshots, choices, truth)
                for plan in PLANS
            }
            cases.append({"missing": missing, "late": late, "by": by})
        report["duplicates" if repeated else "none"] = cases
    return report


def describe(cases, plan):
    result = {}
    for key in ("requests", "best", "issues", "wasted", "withdrawn"):
        values = [case["by"][plan][key] for case in cases]
        result[key] = [min(values), round(sum(values) / len(values), 2), max(values)]
    return result


if __name__ == "__main__":
    data = evaluate()
    require(data == json.loads(REPORT.read_bytes()))
    for kind, cases in data.items():
        print(kind)
        for plan in PLANS:
            print(plan, describe(cases, plan))
