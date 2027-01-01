"""Do rates on other products match? Only grouped counts leave this reducer."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import groupby

from . import patrol_history as original

need = original.require
ROOT = original.ROOT
PLAN = ROOT / "research/catch-renew-firstplan-history-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-firstplan-history.json"
CACHE = "a6f8e80c973aca555d7aa85afb3ce2f83279bed4dc117a30749794f2af58b4e0"
PIN = "047df7a3d36573c308f6195d6461409855549b9ef1e50d27ceb72c5b3901d2e1"


def measure(rows, counts):
    if len(rows) < 2:
        counts["single"] += 1
        return
    counts["groups"] += 1
    counts["products"] += len(rows)
    positive = {r[4] for r in rows if r[4] > 0}
    multiple = len(positive) > 1
    paid = max((r[2] for r in rows if r[4] > 0), default=-1)
    free = min((r[2] for r in rows if not r[4]), default=paid + 1)
    inverted = paid >= free
    counts["multiple"] += int(multiple)
    counts["inverted"] += int(inverted)
    counts["incompatible"] += int(multiple or inverted)
    counts["affected"] += len(rows) if multiple or inverted else 0
    first, *rest = sorted(rows)
    for stamp, _, price, prior, current in rest:
        need(0 <= stamp - first[0] < 3600)
        counts["others"] += 1
        counts["different"] += int(prior != current)
        counts["firstMatch"] += int(first[4] == current)
        counts["yesterdayMatch"] += int(prior == current)
        counts["changedFirstMatch"] += int(prior != current and first[4] == current)
        for pct in (1, 5):
            label = str(pct)
            limit = (price + prior) * (100 - pct) // 100
            hit = price + current <= limit
            estimate = price + first[4] <= limit
            counts[label + "hit"] += int(hit)
            counts[label + "right"] += int(estimate and first[4] == current)
            counts[label + "wrongTotal"] += int(estimate and first[4] != current)
            counts[label + "outside"] += int(estimate and not hit)
            counts[label + "miss"] += int(not estimate and hit)


def summarize(groups, summary):
    shared = Counter()
    same = Counter()
    for rows in groups.values():
        measure(rows, shared)
        if len(rows) == 1:
            same["single"] += 1
            continue
        split = defaultdict(list)
        for row in rows:
            split[row[3]].append(row)
        for part in split.values():
            measure(part, same)
    return {"counts": dict(summary), "shared": dict(shared), "same": dict(same)}


def reduce_archive(reducer=summarize):
    need(
        original.digest(original.SOURCE) == original.ZIP_SHA
        and original.digest(original.CACHE) == CACHE
    )
    result = {}
    groups = defaultdict(list)
    summary = Counter()
    active = None
    with gzip.open(original.CACHE, "rb") as stream:
        rows = (line.rstrip(b"\n").split(b"\t") for line in stream)
        for (run, sku), group in groupby(rows, key=lambda r: (r[0], r[1])):
            if run == b"#":
                continue
            if active != run:
                if active:
                    result[active.decode()] = reducer(groups, summary)
                    groups.clear()
                    summary = Counter()
                active = run
            need(run in (b"1", b"2"))
            summary["items"] += 1
            item = int(sku)
            days = original.parse(group)
            for day, (stamp, offers, _) in days.items():
                if day - 1 not in days:
                    continue
                earlier = days[day - 1][1]
                for seller, new in offers.items():
                    old = earlier.get(seller)
                    if old is None:
                        continue
                    summary["adjacent"] += 1
                    if isinstance(new, str) or isinstance(old, str):
                        summary["invalid"] += 1
                    elif old[2:] != new[2:]:
                        summary["flags"] += 1
                    elif old[0] != new[0]:
                        summary["price"] += 1
                    else:
                        groups[(stamp // 3600, seller, *new[2:])].append(
                            (stamp, item, new[0], old[1], new[1])
                        )
                        summary["included"] += 1
    result[active.decode()] = reducer(groups, summary)
    return {
        "source": original.ZIP_SHA,
        "days": CACHE,
        "plan": original.digest(PLAN),
        "panels": result,
    }


def validate(data):
    need(
        data["source"] == original.ZIP_SHA
        and data["days"] == CACHE
        and data["plan"] == original.digest(PLAN)
    )
    need(set(data["panels"]) == {"1", "2"})
    for name, part in data["panels"].items():
        summary = part["counts"]
        need(summary["items"] == {"1": 1180, "2": 987}[name])
        need(
            summary["adjacent"]
            == sum(summary[k] for k in ("invalid", "flags", "price", "included"))
        )
        for kind in ("shared", "same"):
            stats = part[kind]
            need(all(type(v) is int and v >= 0 for v in stats.values()))
            need(stats["products"] + stats["single"] == summary["included"])
            need(stats["others"] + stats["groups"] == stats["products"])
            need(stats["yesterdayMatch"] + stats["different"] == stats["others"])
            need(
                stats["changedFirstMatch"]
                <= min(stats["different"], stats["firstMatch"])
            )
            need(
                max(stats["multiple"], stats["inverted"])
                <= stats["incompatible"]
                <= stats["groups"]
            )
            need(2 * stats["incompatible"] <= stats["affected"] <= stats["products"])
            for label in ("1", "5"):
                need(stats[label + "hit"] <= stats["different"])
                need(
                    stats[label + "hit"]
                    == stats[label + "right"]
                    + stats[label + "wrongTotal"]
                    - stats[label + "outside"]
                    + stats[label + "miss"]
                )
    return data


def check():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


if __name__ == "__main__":
    expected = check()
    if sys.argv[1:] == ["--rebuild"]:
        need(reduce_archive() == expected)
    else:
        need(not sys.argv[1:])
    print(json.dumps(expected["panels"]))
