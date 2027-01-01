"""Exploratory replay of retention tiers chosen only from the first observed exports."""

import argparse
import json

from tools import lantern_latch_pulse_pool as pool
from tools.sale_times import require, unique

from . import lantern_latch_pulse_pool_field as field

q = field.q
STEM = field.STEM + "-forward"
FILE = q.BASE / f"{STEM}.json"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
PLAN_SHA = "344e0e8661074ab6ec5034ae775271614a16f8bd73ac137fa5736df76634aec4"
PIN = "824b4e236021ba5342cdb696e83c59f4f0ed9983a396d01ab26d067eb02d85d7"
CONTROLS = {
    "shared4": ("shared", 4),
    "shared8": ("shared", 8),
    "fixed32": ("fixed", 32),
}
ARMS = ("chosen", "extra", *CONTROLS)
COUNTS = (
    "early_cut",
    "later_cut",
    "ceiling",
    "final",
    "bytes",
    "zero",
    "cases",
    "eligible",
    "exact",
    "missed",
    "unknown",
    "wrong_start",
    "false_absence",
)


def choose(prefix):
    """No individual limits or later prices enter this decision."""
    width = len(prefix)
    require(width and 1 <= len(prefix[0]) <= pool.LIMITS[-1])
    _, peak = field.demand(prefix)
    tier = next(i for i, k in enumerate(pool.LIMITS) if width * k >= peak)
    return pool.LIMITS[tier], pool.LIMITS[min(tier + 1, len(pool.LIMITS) - 1)]


def blank():
    return {
        arm: dict.fromkeys(COUNTS, 0)
        | {"slots": dict.fromkeys(map(str, pool.LIMITS), 0)}
        for arm in ARMS
    }


def run(block, anchor, method, k):
    """A cut advances monotonically, even when later prices dominate old evidence."""
    book = pool.Book(len(block), k, method)
    for i, batch in enumerate(zip(*block, strict=True), 1):
        book.push(batch)
        if i == anchor:
            first = book.cut.copy()
    counts = dict.fromkeys(COUNTS, 0)
    counts.update(
        early_cut=int(any(first)),
        later_cut=int(first != book.cut),
        ceiling=len(block) * k,
        final=sum(map(len, book.pairs)),
        bytes=len(pool.p.encode(book.records())),
    )
    for j, row in enumerate(block):
        cap = row[0] * 95 // 100
        if not cap:
            counts["zero"] += 1
            continue
        target = field.truth(row, cap, anchor)
        answer = book.query(j, cap, anchor)
        counts["cases"] += 1
        counts["eligible"] += target is not None
        counts["exact"] += target is not None and target == answer
        counts["missed"] += target is not None and target != answer
        counts["unknown"] += answer == pool.UNKNOWN
        counts["wrong_start"] += answer not in (None, pool.UNKNOWN) and answer != target
        counts["false_absence"] += answer is None and target is not None
    return counts


def add(stats, block, anchor):
    require(0 < anchor < len(block[0]))
    k, larger = choose([r[:anchor] for r in block])
    choices = {"chosen": ("shared", k), "extra": ("shared", larger), **CONTROLS}
    cache = {}
    for arm, key in choices.items():
        if key not in cache:
            cache[key] = run(block, anchor, *key)
        row = stats[arm]
        row["slots"][str(key[1])] += 1
        for name, count in cache[key].items():
            row[name] += count


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    panels = {}
    for key, (_, length, anchor, width) in field.PANELS.items():
        support, blocks = field.groups(key)
        require(len(blocks) == support["groups"] > 0)
        stats = blank()
        for block in blocks:
            require(len(block) == width and all(len(row) == length for row in block))
            add(stats, block, anchor)
        panels[key] = {
            "groups": len(blocks),
            "anchor": anchor,
            "length": length,
            "width": width,
            "results": stats,
        }
    return {
        "plan": PLAN_SHA,
        "reference": field.PIN,
        "credit": field.CREDIT,
        "panels": panels,
    }


def check(doc):
    reference = field.read()
    require(set(doc) == {"plan", "reference", "credit", "panels"})
    require(doc["plan"] == PLAN_SHA == q.digest(PLAN.read_bytes()))
    require(doc["credit"] == field.CREDIT and doc["reference"] == field.PIN)
    require(doc["panels"].keys() == field.PANELS.keys())
    for key, (_, length, anchor, width) in field.PANELS.items():
        prior = reference["panels"][key]
        groups = prior["support"]["groups"]
        panel = doc["panels"][key]
        rows = panel["results"]
        require(
            panel
            == {
                "length": length,
                "width": width,
                "anchor": anchor,
                "groups": groups,
                "results": rows,
            }
        )
        require(set(rows) == set(ARMS))
        common = prior["results"]["4"]["fixed"]["95"]
        for arm, row in rows.items():
            require(set(row) == {"slots", *COUNTS})
            slots = row["slots"]
            require(set(slots) == set(map(str, pool.LIMITS)))
            require(all(type(v) is int and v >= 0 for v in slots.values()))
            require(all(type(row[k]) is int and row[k] >= 0 for k in COUNTS))
            require(
                sum(slots.values()) == groups
                and row["ceiling"] == width * sum(int(k) * n for k, n in slots.items())
            )
            require(
                groups * width <= row["final"] <= row["ceiling"] and row["bytes"] > 0
            )
            require(row["early_cut"] <= groups and row["later_cut"] <= groups)
            require(all(row[k] == common[k] for k in ("zero", "cases", "eligible")))
            require(row["exact"] + row["missed"] == row["eligible"])
            require(row["missed"] <= row["unknown"] <= row["cases"])
            require(row["wrong_start"] == row["false_absence"] == 0)
            if arm not in CONTROLS:
                require(row["early_cut"] == 0)
                continue
            policy, k = CONTROLS[arm]
            expected = prior["results"][str(k)][policy]
            require(slots[str(k)] == groups)
            require(all(row[f] == expected["95"][f] for f in ("missed", "unknown")))
            require(
                all(
                    row[f] == expected["space"][f]
                    for f in ("ceiling", "final", "bytes")
                )
            )
        shifted = dict.fromkeys(map(str, pool.LIMITS), 0)
        for i, limit in enumerate(pool.LIMITS):
            larger = pool.LIMITS[min(i + 1, len(pool.LIMITS) - 1)]
            shifted[str(larger)] += rows["chosen"]["slots"][str(limit)]
        require(shifted == rows["extra"]["slots"])


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(PIN == q.digest(raw) and q.canonical(doc) == raw)
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    report = read()
    if parser.parse_args().replay:
        require(measure() == report)
    for name, panel in report["panels"].items():
        print(
            name,
            "groups",
            panel["groups"],
            "later cuts / missed starts",
            {k: (v["later_cut"], v["missed"]) for k, v in panel["results"].items()},
        )
