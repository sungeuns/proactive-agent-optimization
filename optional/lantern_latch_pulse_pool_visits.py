"""Count every observed entry, including those gone by the next scheduled read."""

import argparse
import json
import sys
from collections import Counter

from tools.lantern_latch_pulse_pool import UNKNOWN, Book
from tools.sale_times import require, unique

from . import lantern_latch_pulse_pool_audit as audit
from . import lantern_latch_pulse_pool_field as field

q = field.q
STEM = field.STEM + "-visits"
PLAN = q.ROOT / "research" / (STEM + "-plan.ko.md")
PLAN_SHA = "2c81b9ec9a8b205b2dc460caafdbd4bbc1e2c433be7855fb8f63f7611796685c"
FILE = q.BASE / (STEM + ".json")
PIN = "711031852efcea91c68861e0043c5cdfeda87b1c9aa5e586c74042b821142b75"
INTERVALS = (1, 2, 5, 10, 20)
POLICIES = ("fixed", "shared")
PANELS = ("feb", "sep")
KEYS = (
    "episodes",
    "ceiling",
    "ended",
    "current_only",
    "fixed",
    "shared",
    "fixed_fallback",
    "shared_fallback",
    "reads",
)
SOURCE = field.CREDIT["pricecatcher"] | {
    "sha256": field.NEW,
    "changes": "Counted every observed threshold crossing after registration among synchronized ten-product blocks. Simulated reads only.",
}


def blank():
    return {str(k): dict.fromkeys(KEYS, 0) for k in INTERVALS}


def accumulate(results, block):
    """Build once per seller. A reader only sees its scheduled snapshots."""
    require(len(block) == 10 and all(len(path) == 25 for path in block))
    caps = [path[0] * 95 // 100 for path in block]
    require(all(caps))
    books = {method: Book(10, 4, method) for method in POLICIES}
    origin = [0] * 10
    entries = 0
    for t, values in enumerate(zip(*block, strict=True), 1):
        for book in books.values():
            book.push(values)
        if t <= 5:
            continue
        for i, cap in enumerate(caps):
            if values[i] > cap:
                origin[i] = 0
            elif block[i][t - 2] > cap:
                origin[i] = t
                entries += 1
        for interval in INTERVALS:
            if (t - 5) % interval:
                continue
            anchor = t - interval
            row = results[str(interval)]
            row["reads"] += 1
            for i, cap in enumerate(caps):
                available = origin[i] > anchor
                endpoint = block[i][anchor - 1] > cap >= values[i]
                require(not endpoint or available)
                row["ceiling"] += available
                row["current_only"] += endpoint
                for method, book in books.items():
                    answer = book.query(i, cap, anchor)
                    target = origin[i] if available else None
                    require(answer == UNKNOWN or answer == target)
                    exact = available and answer == target
                    row[method] += exact
                    row[method + "_fallback"] += exact or endpoint
    for row in results.values():
        row["episodes"] += entries
        row["ended"] = row["episodes"] - row["ceiling"]


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    doc = {"plan": PLAN_SHA, "credit": SOURCE, "panels": {}}
    for name in PANELS:
        print(name, file=sys.stderr, flush=True)
        support, blocks = field.groups(name)
        raw = json.dumps(blocks, default=list, separators=(",", ":")).encode()
        require(
            q.digest(raw) == audit.BLOCKS[name] and support["groups"] == len(blocks)
        )
        rows = blank()
        for block in blocks:
            accumulate(rows, block)
        doc["panels"][name] = {"groups": len(blocks), "intervals": rows}
    check(doc)
    return doc


def check(doc):
    require(doc.keys() == {"plan", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == q.digest(PLAN.read_bytes()))
    require(doc["credit"] == SOURCE and doc["panels"].keys() == set(PANELS))
    published = audit.report()["panels"]
    totals = {str(k): Counter() for k in INTERVALS}
    for name, panel in doc["panels"].items():
        ref = published[name]
        blocks = panel["groups"]
        require(type(blocks) is int and blocks == ref["fixed"]["groups"])
        rows = panel["intervals"]
        require(
            panel.keys() == {"groups", "intervals"} and rows.keys() == blank().keys()
        )
        for key, row in rows.items():
            require(row.keys() == set(KEYS))
            require(all(type(n) is int and n >= 0 for n in row.values()))
            require(row["reads"] == blocks * (20 // int(key)))
            require(
                row["episodes"]
                == rows["1"]["episodes"]
                == row["ceiling"] + row["ended"]
            )
            require(
                row["fixed"] <= row["shared"]
                and row["fixed_fallback"] <= row["shared_fallback"]
            )
            for policy in POLICIES:
                require(
                    max(row["current_only"], row[policy])
                    <= row[policy + "_fallback"]
                    <= row["ceiling"]
                )
                require(row[policy + "_fallback"] <= row[policy] + row["current_only"])
                if key == "1":
                    require(row["current_only"] == row[policy] == row["episodes"])
                if key == "20":
                    require(
                        row[policy] == ref[policy]["exact"]
                        and row[policy + "_fallback"] == ref[policy]["with_fallback"]
                    )
                    require(
                        row["current_only"] == ref[policy]["current_only"]
                        and row["ceiling"] == ref[policy]["eligible"]
                    )
            totals[key].update(row)
    return totals


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = read()
    if parser.parse_args().replay:
        require(measure() == saved)
    print(json.dumps(check(saved), sort_keys=True))
