"""Verify fresh Store API sessions, denied stock and response timing offline."""

import json
from statistics import median

from . import catch_renew_finishline_native as base
from . import catch_renew_wave_fork_capture as capture
from . import catch_renew_wave_fork_stream_capture as pipe
from .catch_renew_shelfstart_woo import (
    HELD,
    IDS,
    OUT,
    SKU,
    VERSIONS,
    check,
    digest,
    same,
)

PIN = "31e56814970d95a4b2362cd1c77156ff2d8da677ebeb8479f75b14f211d1a017"
SECOND = "ac7d75c0b84fbd1a5eba7eb2dead0e9d6a05dcaf17fc846521e24aa7758604ad"
RULES = ("control", "after-1", "first-1", "after-4", "first-4", "held", "fee", "coast")
ARMS = ("two", "split", "fork")


def read(stream=False):
    source = pipe if stream else capture
    raw = source.OUT.read_bytes()
    check(digest(raw) == (SECOND if stream else PIN), "altered trial")
    record = json.loads(raw)
    same(record["sources"], source.sources(), "changed input")
    return record["shop"]


def expected(key, rule, position=1):
    if rule == "held" and key in ("OW-C", "OW-H"):
        return {"status": 400, "error": HELD if key == "OW-C" else OUT}
    zone = "63122" if rule == "coast" else "04524"
    shipping = base.SHIPPING[zone]
    charge = rule == "fee" and key == "OW-B"
    if "-" in rule:
        side, cut = rule.split("-")
        charge = (position <= int(cut)) == (side == "first")
    fee = int(charge)
    return {
        "status": 201,
        "zone": zone,
        "items": [[key, IDS[key], 1]],
        "costs": [96000, shipping, fee, 96000 + shipping + fee],
    }


def eligible(row):
    return row["status"] == 201 and row["costs"][-1] <= 100000


def inspect(entry, skus, rule, stream=False):
    arm = entry["arm"]
    batch = arm == "split"
    size = 1 if arm == "two" else 4
    check(type(entry["childCpuUs"]) is int and entry["childCpuUs"] > 0, "missing CPU")
    check(len(entry["parts"]) * size == 8, "response count")
    output = []
    for start, finish, part in entry["parts"]:
        keys = {"rows", "started", "finished", "outer"}
        if arm == "fork":
            keys.update(("newGuests", "newConnections"))
            same([part["newGuests"], part["newConnections"]], [4, 4], "child isolation")
            if stream:
                keys.add("receiptNs")
                times = part["receiptNs"]
                check(
                    len(times) == 4
                    and all(type(t) is int for t in times)
                    and start < times[0] < times[1] < times[2] < times[3] < finish,
                    "stream order",
                )
        check(set(part) == keys, "unexpected payload")
        same(part["outer"], 207 if batch else None, "batch envelope")
        check(len(part["rows"]) == size * (2 if batch else 1), "cart count")
        for i in range(size):
            key = skus[len(output)]
            row = part["rows"][2 * i if batch else i]
            if batch:
                same(
                    part["rows"][2 * i + 1],
                    {"cleared": True, "status": 200},
                    "cart reset",
                )
            same(
                row, expected(key, rule, i + 1 if batch else 1), "cart or session price"
            )
            output.append((row, finish - entry["start"]))
    return output


def millis(n):
    return round(n / 1e6, 3)


def summarize(records):
    counts = {}
    for arm in records[0]:
        timings = [record[arm]["elapsed"] for record in records]
        firsts = [min(t for _, t in record[arm]["items"]) for record in records]
        samples = [
            (actual[0], reference[0], actual[1])
            for record in records
            for actual, reference in zip(
                record[arm]["items"], record["two"]["items"], strict=True
            )
        ]
        counts[arm] = {
            "samples": len(samples),
            "exact": sum(a == b for a, b, _ in samples),
            "miss": sum(eligible(b) and not eligible(a) for a, b, _ in samples),
            "wrong": sum(eligible(a) and not eligible(b) for a, b, _ in samples),
            "stockErrors": sum(a["status"] == 400 for a, _, _ in samples),
            "valid": sum(eligible(b) for _, b, _ in samples),
            "allMs": millis(median(timings)),
            "lastMs": millis(
                median(max(t for _, t in r[arm]["items"]) for r in records)
            ),
            "firstMs": millis(median(firsts)),
            "rangeMs": [millis(min(timings)), millis(max(timings))],
            "cpuMs": round(median(r[arm]["cpu"] for r in records) / 1000, 3),
            "beforeMs": {
                str(n): {
                    "exact": sum(a == b and t < n * 1000000 for a, b, t in samples),
                    "valid": sum(
                        a == b and eligible(b) and t < n * 1000000
                        for a, b, t in samples
                    ),
                }
                for n in (250, 500, 1000)
            },
            "fasterThanFresh": sum(
                r[arm]["elapsed"] < r["two"]["elapsed"] for r in records
            ),
        }
    return counts


def audit(doc, stream=False):
    records = []
    mono = wall = 0
    check(len(doc["runs"]) == 2, "store count")
    for rep, shop in enumerate(doc["runs"]):
        same(shop["versions"], VERSIONS, "runtime")
        same(shop["ids"], IDS, "products")
        same(shop["end"], [0, 0, 0], "store cleanup")
        order = -1 if rep else 1
        keys = SKU[::order]
        same([s["rule"] for s in shop["scenes"]], RULES[::order], "scenes")
        for j, scene in enumerate(shop["scenes"]):
            rule = scene["rule"]
            held = rule == "held"
            same(scene["state"]["counts"], [2, 2, int(held)], "reservation")
            public = scene["public"]
            same(
                public["items"],
                {k: [IDS[k], 96000, not held or k != "OW-H", True] for k in keys},
                "price and inventory",
            )
            same(public["held"], {k: int(held and k == "OW-C") for k in keys}, "held")
            same(public["rates"], base.SHIPPING, "shipping")
            check(wall <= scene["state"]["at"] <= public["at"], "event order")
            wall = public["at"]
            shift = RULES.index(rule) % 3
            expected_arms = (ARMS[shift:] + ARMS[:shift])[::order]
            entries = scene["arms"]
            same([r["arm"] for r in entries], expected_arms, "arm order")
            if j == 0:
                same([r["arm"] for r in shop["warm"]], ARMS, "warmup")
                entries = shop["warm"] + entries
            record = {}
            for entry in entries:
                arm = entry["arm"]
                # A split and a fork both release exactly four results per parent.
                mono, wall = base.chronology(
                    entry | {"arm": "split" if arm == "fork" else arm}, mono, wall
                )
                record[arm] = {
                    "items": inspect(entry, keys, rule, stream),
                    "elapsed": entry["stop"] - entry["start"],
                    "cpu": entry["childCpuUs"],
                }
                if stream and arm == "fork":
                    deltas = [
                        t - entry["start"]
                        for _, _, p in entry["parts"]
                        for t in p["receiptNs"]
                    ]
                    record["stream"] = record[arm] | {
                        "items": [
                            (row, t)
                            for (row, _), t in zip(
                                record[arm]["items"], deltas, strict=True
                            )
                        ]
                    }
            records.append(record)
    return summarize(records)


def verify():
    return {"original": audit(read()), "pipe": audit(read(True), True)}


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
