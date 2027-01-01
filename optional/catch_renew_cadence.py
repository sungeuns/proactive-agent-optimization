"""Private replay of interval sampling, scored on distinct observed discount runs."""

import argparse
import json
from collections import Counter

from . import catch_renew_holdout as h

cal, check, encode = h.cal, h.check, h.encode
PLAN = cal.PLAN.with_name("catch-renew-cadence-plan.ko.md")
FILE = cal.FILE.with_name("catch-renew-cadence.json")
PIN = "bad83baa94abae7d54d470ebc94ec39ef98ab94c52b6891334c16c5e40b3568b"
RESULT = "fb7069da1a6d82ce0a5ef0deafa8719203db5feca7f83a91bea6e336abafd00d"
STEPS = (1, 2, 4, 7, 14)
METHODS = ("changed", "drop", "local", "union", "seller")
SCORES = ("hit", "same_hit", "outside", "repeat", "partial")
STATS = (
    "enrolled",
    "gap",
    "observations",
    "closed",
    "eligible",
    "same",
    "end_partial",
    "gap_partial",
    "end_eligible",
    "gap_eligible",
)
COVER = ("visited", "reachable", "same_reachable", "sample_equal", "same_sample_equal")


def load(lab):
    paths = {}
    audit = Counter(rows=0, invalid=0, repeated=0)
    for file in lab.metadata():
        rows = cal.read(file, audit, lab.DATA)
        for key, path in paths.items():
            if path[-1]:
                path.append(rows.get(key, 0))
        for key, value in rows.items():
            if value > 0 and key not in paths:
                paths[key] = [value]
    return paths, dict(audit)


def reference(values, stats):
    """Build one running public record and retrospective grade per point. No enrollment before index 0."""
    gap = values[-1] == 0
    end = len(values) - int(gap)
    check(end and values[0] > 0)
    stats["enrolled"] += 1
    stats["gap"] += int(gap)
    stats["observations"] += end - 1
    seller = [0] * end
    episode = [0] * end
    eligible = set()
    same = set()
    index = 1
    last = 0
    previous = values[0]
    while index < end:
        value = values[index]
        if value < 0:
            last = index
            index += 1
            continue
        check(value > 0)
        start = index
        while index < end and values[index] > 0:
            seller[index] = last
            index += 1
        if last:
            satisfies = min(values[start:index]) < -values[last]
            if index == end:
                key = "gap" if gap else "end"
                stats[key + "_partial"] += 1
                stats[key + "_eligible"] += int(satisfies)
                episode[start:index] = [-1] * (index - start)
            else:
                stats["closed"] += 1
                episode[start:index] = [start] * (index - start)
                if satisfies:
                    eligible.add(start)
                    if values[start] == previous:
                        same.add(start)
        previous = values[index - 1]
    stats["eligible"] += len(eligible)
    stats["same"] += len(same)
    return seller, episode, eligible, same


def blank():
    return {
        str(k): ([0] * len(COVER), [[0] * len(SCORES) for _ in METHODS]) for k in STEPS
    }


def score(values, stats, runs):
    seller, episode, eligible, same = reference(values, stats)
    end = len(episode)
    # A constant enrollment price with no observed normal produces no candidates.
    if not any(seller) and all(v == values[0] or v < 0 for v in values[1:end]):
        return
    for step in STEPS:
        cover, methods = runs[str(step)]
        for offset in range(1, min(step + 1, end)):
            last_price = last_discount = values[0]
            local = used = visited = reachable = 0
            credited = [0] * len(METHODS)
            for i in range(offset, end, step):
                current = values[i]
                if current < 0:
                    last_price = local = -current
                    continue
                changed = current != last_discount
                drop = current < last_price
                witnessed = current < local
                if witnessed:
                    local = 0
                stamp = seller[i]
                offered = stamp > used and current < -values[stamp]
                if offered:
                    used = stamp
                last_price = last_discount = current
                # Future closure and opportunity labels enter only after all five decisions.
                run = episode[i]
                valid = run > 0 and current < -values[stamp]
                if run in eligible and visited != run:
                    cover[0] += 1
                    visited = run
                if valid and reachable != run:
                    cover[1] += 1
                    cover[2] += run in same
                    cover[3] += not changed
                    cover[4] += run in same and not changed
                    reachable = run
                if not (changed or drop or witnessed or offered):
                    continue
                for j, selected in enumerate(
                    (changed, drop, witnessed, witnessed or changed, offered)
                ):
                    if not selected:
                        continue
                    totals = methods[j]
                    if run < 0:
                        totals[4] += 1
                    elif not valid:
                        totals[2] += 1
                    elif credited[j] == run:
                        totals[3] += 1
                    else:
                        credited[j] = run
                        totals[0] += 1
                        totals[1] += run in same


def summarize(paths):
    stats = dict.fromkeys(STATS, 0)
    runs = blank()
    for values in paths:
        score(values, stats, runs)
    cases = {}
    for step, (cover, table) in runs.items():
        cases[step] = {
            **dict(zip(COVER, cover, strict=True)),
            "methods": {
                name: dict(zip(SCORES, row, strict=True))
                for name, row in zip(METHODS, table, strict=True)
            },
        }
    return {"stats": stats, "cases": cases}


def extract(lab):
    paths, audit = load(lab)
    regions = {}
    for i, cc in enumerate(cal.MARKETS):
        regions[cc] = summarize(v for key, v in paths.items() if key % 8 == i)
    return {"audit": audit, "regions": regions}


def replay():
    check(cal.digest(PLAN) == PIN)
    return {
        "plan": PIN,
        "panels": {name: extract(lab) for name, lab in h.PANEL.items()},
    }


def counts(row, fields, limit):
    check(type(row) is dict and set(row) == set(fields))
    for value in row.values():
        h.integer(value, 0, limit)


def validate(region, limit):
    check(type(region) is dict and set(region) == {"stats", "cases"})
    stats = region["stats"]
    counts(stats, STATS, limit)
    n = stats["observations"]
    check(stats["same"] <= stats["eligible"] <= stats["closed"] <= n)
    check(stats["gap"] <= stats["enrolled"])
    check(stats["gap_eligible"] <= stats["gap_partial"] <= stats["gap"])
    check(
        stats["end_eligible"]
        <= stats["end_partial"]
        <= stats["enrolled"] - stats["gap"]
    )
    check(stats["enrolled"] + n <= limit)
    cases = region["cases"]
    check(type(cases) is dict and set(cases) == {str(k) for k in STEPS})
    for step in STEPS:
        case = cases[str(step)]
        check(type(case) is dict and set(case) == {*COVER, "methods"})
        counts({key: case[key] for key in COVER}, COVER, n)
        seen, found, same = case["visited"], case["reachable"], case["same_reachable"]
        check(same <= found <= seen <= step * stats["eligible"])
        check(
            stats["eligible"] <= found and stats["same"] <= same <= step * stats["same"]
        )
        check(case["same_sample_equal"] <= min(same, case["sample_equal"]))
        check(case["sample_equal"] <= found)
        check(case["sample_equal"] - case["same_sample_equal"] <= found - same)
        methods = case["methods"]
        check(type(methods) is dict and set(methods) == set(METHODS))
        for row in methods.values():
            counts(row, SCORES, n)
            check(row["same_hit"] <= min(same, row["hit"]))
            check(row["hit"] - row["same_hit"] <= found - same)
            check(sum(row.values()) - row["same_hit"] <= n)
        seller, local = methods["seller"], methods["local"]
        check(seller["hit"] == found and seller["same_hit"] == same)
        check(seller["outside"] == seller["repeat"] == local["repeat"] == 0)
        check(
            seller["partial"] <= step * (stats["gap_eligible"] + stats["end_eligible"])
        )
        for key in ("hit", "same_hit", "outside", "partial"):
            check(
                max(local[key], methods["changed"][key])
                <= methods["union"][key]
                <= local[key] + methods["changed"][key]
            )
        if step == 1:
            check(local == seller)
            check(seller["partial"] == stats["gap_eligible"] + stats["end_eligible"])
    for a, b in ((1, 2), (2, 4), (2, 14), (7, 14)):
        for key in ("visited", "reachable", "same_reachable"):
            check(a * cases[str(b)][key] <= b * cases[str(a)][key])


def report(doc):
    check(type(doc) is dict and set(doc) == {"panels", "plan"})
    check(doc["plan"] == cal.digest(PLAN) == PIN)
    check(type(doc["panels"]) is dict and doc["panels"].keys() == h.PANEL.keys())
    results = {}
    for name, lab in h.PANEL.items():
        check(cal.digest(lab.FILE) == lab.RESULT)
        archive = json.loads(lab.FILE.read_bytes())
        panel = doc["panels"][name]
        check(type(panel) is dict and set(panel) == {"regions", "audit"})
        check(encode(panel["audit"]) == encode(archive["audit"]))
        regions = panel["regions"]
        check(type(regions) is dict and set(regions) == set(cal.MARKETS))
        for region in regions.values():
            validate(region, archive["audit"]["rows"])
        results[name] = cal.combine(list(regions.values()))
        validate(results[name], archive["audit"]["rows"])
    results["overall"] = cal.combine(list(results.values()))
    return results


def verify():
    check(cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    result = verify()
    if args.replay:
        check(encode(replay()) == FILE.read_bytes())
    print(json.dumps(result, sort_keys=True))
