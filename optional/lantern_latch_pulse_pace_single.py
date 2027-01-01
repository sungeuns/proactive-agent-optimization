"""Follow-up on one private watch per catalog. Includes all broadcast traffic."""

import argparse
import json
from collections import defaultdict

from tools.sale_times import require, unique

from . import lantern_latch_pulse_pace_calendar as cal
from . import lantern_latch_pulse_pace_field as field

q = field.q
STEM = "lantern-latch-pulse-pace-single"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = q.BASE / f"{STEM}.json"
PLAN_SHA = "f316a2a2a082a7380316967ae460f928a373fc49bb96d7497feb8670a1588bd8"
PIN = "2d140fd03fa0b4d206712e861f90c57ca4b5cc0cca7610a0ee967445d9fb49e6"
PANELS = {
    "may25": (
        "2025-05",
        "5ecfba130f1450ab0f2eee60aeae4da5315d026cab67fe975a6b9dfae44ad175",
    ),
    "mar26": (
        "2026-03",
        "e6894b7b717b2e0387a331ace2b1086b64d828cd22c5c613843ce9c2aea07b39",
    ),
}
CREDIT = field.CREDIT | {
    "sha256": dict(PANELS.values()),
    "changes": "Selected synchronous price series, rotating one watched item per ten-item catalog. Simulated private caps and four checks. No user or notification data.",
}
SINGLE = ("periodic", "trained", "bell", "items", "band", "range", "late", "lost")
MULTI = ("periodic", "trained", "range", "pool_range")
SETS = {"single": SINGLE, "low": MULTI, "all": MULTI}
FIELDS = (
    "found",
    "missed",
    "wrong",
    "reads",
    "signals",
    "bytes",
    "hint_bytes",
    "discarded",
    "early",
    "worse",
    "better",
    "won",
    "lost",
)


def limits(sample, i, block):
    require(sample in SETS and len(block) == 10)
    pct = 90 if sample == "low" else 95
    return tuple(
        row[0] * pct // 100 if sample != "single" or j == i % 10 else None
        for j, row in enumerate(block)
    )


def blank(sample):
    return {
        "episodes": 0,
        "arms": {arm: dict.fromkeys(FIELDS, 0) for arm in SETS[sample]},
    }


def score(result, sample, pack, packets):
    known = []
    for (i, block), packet in zip(pack, packets, strict=True):
        caps = limits(sample, i, block)
        events, ticks = field.annotate(block, packet, caps)
        result["episodes"] += len(events)
        known.append((block, caps, events, ticks))
    frames = [item[-1] for item in known]
    baseline = []
    for arm in SETS[sample]:
        rule, mode = field.ARMS[arm]
        if arm in ("late", "lost"):
            rule = "first"
        times = {"periodic": field.PERIODIC, "trained": cal.TRAINED}.get(arm, ())
        visits, traffic = field.schedule(packets, frames, rule, mode, times)
        for i, when in enumerate(visits):
            found, row = field.noted(*known[i], when)
            if sample == "single" and arm == "range":
                # A single watch can cover at most one new episode per read.
                # With exact immediate triggers it must catch the first four.
                block, caps, _, _ = known[i]
                j = next(j for j, cap in enumerate(caps) if cap is not None)
                starts = [
                    (j, t)
                    for t in range(6, 26)
                    if block[j][t - 1] <= caps[j] < block[j][t - 2]
                ]
                require(found == set(starts[:4]) and row["early"] == len(found))
            if arm == "periodic":
                baseline.append(found)
            row.update(traffic[i])
            row["better"] = int(len(found) > len(baseline[i]))
            row["worse"] = int(len(found) < len(baseline[i]))
            row["won"] = len(found - baseline[i])
            row["lost"] = len(baseline[i] - found)
            for k in FIELDS:
                result["arms"][arm][k] += row[k]


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    doc = {"plan": PLAN_SHA, "credit": CREDIT, "panels": {}}
    for name, (month, sha) in PANELS.items():
        raw = field.field.d.daily(month, sha, 31)
        support, paths = field.field.panel.cohorts(raw, 25)
        groups = defaultdict(list)
        n = 0
        for (_, mask), rows in paths.items():
            for start in range(0, len(rows) - 9, 10):
                groups[mask].append(
                    (n, [tuple(row) for row in rows[start : start + 10]])
                )
                n += 1
        results = {s: blank(s) for s in SETS}
        for bucket in groups.values():
            for start in range(0, len(bucket), 32):
                pack = bucket[start : start + 32]
                packets = [field.wires(block) for _, block in pack]
                for sample, result in results.items():
                    score(result, sample, pack, packets)
        doc["panels"][name] = {"support": support | {"groups": n}, "results": results}
    check(doc)
    return doc


def check(doc):
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    require(doc["credit"] == CREDIT and doc["panels"].keys() == PANELS.keys())
    for panel in doc["panels"].values():
        n = panel["support"]["groups"]
        require(n > 0 and panel["results"].keys() == SETS.keys())
        for sample, data in panel["results"].items():
            arms = data["arms"]
            require(arms.keys() == set(SETS[sample]))
            for arm, row in arms.items():
                require(
                    set(row) == set(FIELDS)
                    and all(type(v) is int and v >= 0 for v in row.values())
                )
                require(
                    row["found"] + row["missed"] == data["episodes"]
                    and row["wrong"] == 0
                )
                require(
                    row["found"] == arms["periodic"]["found"] + row["won"] - row["lost"]
                )
                require(
                    row["early"] <= row["found"] and row["worse"] + row["better"] <= n
                )
                require(
                    row["reads"] <= 4 * n
                    if arm == "pool_range"
                    else row["reads"] == 4 * n
                )
                if arm in ("periodic", "trained"):
                    require(row["signals"] == row["hint_bytes"] == 0)
                else:
                    require(row["signals"] == arms["range"]["signals"] <= 20 * n)
                    require(row["hint_bytes"] >= row["signals"] * 2)
                if arm in ("late", "lost", "pool_range"):
                    require(row["hint_bytes"] == arms["range"]["hint_bytes"])
                require(
                    row["discarded"] <= row["signals"]
                    and (arm in ("late", "lost") or not row["discarded"])
                )


def totals(doc, sample="single", keys=tuple(PANELS)):
    result = blank(sample)
    for k in keys:
        data = doc["panels"][k]["results"][sample]
        result["episodes"] += data["episodes"]
        for arm, row in data["arms"].items():
            for key, value in row.items():
                result["arms"][arm][key] += value
    return result


def read():
    raw = FILE.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(data))
    check(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = read()
    if parser.parse_args().replay:
        require(measure() == saved)
    print({k: v["missed"] for k, v in totals(saved)["arms"].items()})
