"""Offline, per-response audit of independent and shared Woo cart trials."""

import argparse
import json
import statistics
from pathlib import Path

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

ROOT = Path(__file__).resolve().parents[1]
STEM = "catch-renew-finishline-native"
PATH = ROOT / "results/measured" / (STEM + ".json")
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
SOURCE = ROOT / "optional" / "catch_renew_finishline_native.php"
LIVE = SOURCE.with_name("catch_renew_finishline_native_live.py")
PINS = {
    PATH: "7415eafe53c0b000ee41b2fe2645f644ee37d0d6d027dfef870e0de5651f1d5b",
    PLAN: "f5658f8602f010bad8f3bad2f8fa6edae36900d9ffee0ed86adad82abc8cc4df",
    SOURCE: "02f311481b345939d349142aee3edc1df6da6cadae6a4d4169bbfb0cd10dee4e",
    LIVE: "3a8e6c7979f44a4b752b239f161729ff3a139c5a4a3ed339c66dd0f0a1004b7c",
}
PRICES = dict(
    zip(SKU, (95000, 96000, 96000, 96001, 96000, 95000, 97000, 96000), strict=True)
)
SHIPPING = {"04524": 4000, "63122": 4001}
ARMS = ["serial", "two", "plain", "reset", "split", "loop"]
SCENES = [(m, z) for m in ("base", "fee", "held") for z in SHIPPING]
GROUP_SIZES = {"serial": 1, "two": 1, "split": 4}
LIMITS = (250, 500, 1000)


def read():
    for file, pin in PINS.items():
        check(digest(file.read_bytes()) == pin, "changed trial evidence")
    return json.loads(PATH.read_bytes())


def expected(cart, zone, mode):
    unit = sum(PRICES[k] for k in cart)
    fee = int("OW-B" in cart and mode != "base")
    shipping = SHIPPING[zone]
    return {
        "status": 201,
        "items": [[k, IDS[k], 1] for k in cart],
        "zone": zone,
        "costs": [unit, shipping, fee, unit + shipping + fee],
    }


def inspect(parts, arm, skus, mode, zone):
    # Rebuild every expected line independently, including the order of errors.
    width = GROUP_SIZES.get(arm, 8)
    reset = arm in ("reset", "loop", "split")
    batch = arm in ("plain", "reset", "split")
    check(len(parts) * width == 8, "wrong part count")
    observed = []
    for i, (_, ret, doc) in enumerate(parts):
        same(doc["outer"], 207 if batch else None, "batch envelope")
        rows = doc["rows"]
        check(len(rows) == width * (1 + int(reset)), "missing subresponse")
        cart = []
        previous = 0
        for idx, k in enumerate(skus[i * width : (i + 1) * width]):
            row = rows[idx * (1 + int(reset))]
            if reset:
                same(rows[2 * idx + 1], {"cleared": True, "status": 200}, "empty cart")
            if mode == "held" and k in ("OW-C", "OW-H"):
                same(
                    row, {"status": 400, "error": HELD if k == "OW-C" else OUT}, "stock"
                )
                delta = None
            else:
                if arm != "plain":
                    cart.clear()
                cart.append(k)
                same(row, expected(cart, zone, mode), "cart contents or totals")
                delta = row["costs"][-1] - previous
                previous = row["costs"][-1]
            observed.append((row, ret, delta))
    return observed


def chronology(entry, mono, wall):
    start, stop = entry["start"], entry["stop"]
    check(type(start) is type(stop) is int and mono <= start < stop, "trial clock")
    latest = wall
    concurrency = []
    for t, f, result in entry["parts"]:
        a, b = result["started"], result["finished"]
        check(
            type(t) is type(f) is int and start <= t < f <= stop, "chunk outside trial"
        )
        check(
            type(a) is type(b) is int
            and wall <= a <= b
            and (b - a - 1) * 1000000 <= f - t,
            "store clock",
        )
        latest = max(latest, b)
        concurrency.extend(((t, 1), (f, -1)))
    level = 0
    for _, delta in sorted(concurrency):
        level += delta
        check(level <= (2 if entry["arm"] in ("two", "split") else 1), "worker budget")
    return stop, latest


def audit(doc):
    timings = {k: [] for k in ARMS}
    firsts = {k: [] for k in ARMS}
    within = {k: [0] * len(LIMITS) for k in ARMS}
    fits = {k: [0] * len(LIMITS) for k in ARMS}
    exact = dict.fromkeys(ARMS, 0)
    errors = eligible = delta_hits = delta_wrong = naive_hits = naive_wrong = 0
    mono = wall = 0
    check(len(doc["runs"]) == 2, "shop count")
    for i, run in enumerate(doc["runs"]):
        same(run["end"], [0, 0, 0], "draft cleanup")
        same(run["ids"], IDS, "product IDs")
        same(run["versions"], VERSIONS, "runtime versions")
        skus = SKU[::-1] if i else SKU
        expected_scenes = SCENES[::-1] if i else SCENES
        same(
            [(s["mode"], s["zone"]) for s in run["scenes"]],
            expected_scenes,
            "scene order",
        )
        for j, scene in enumerate(run["scenes"]):
            mode, zone = scene["mode"], scene["zone"]
            public, state = scene["public"], scene["state"]
            check(
                type(state["at"]) is type(public["at"]) is int
                and wall <= state["at"] <= public["at"],
                "scene clock",
            )
            wall = public["at"]
            same(state["counts"], [2, 2, int(mode == "held")], "draft state")
            same(public["rates"], SHIPPING, "shipping")
            same(
                public["held"],
                {k: int(mode == "held" and k == "OW-C") for k in SKU},
                "holds",
            )
            same(
                public["items"],
                {
                    k: [IDS[k], PRICES[k], mode != "held" or k != "OW-H", True]
                    for k in SKU
                },
                "catalog",
            )
            if j == 0:
                same([a["arm"] for a in run["warm"]], ARMS, "warmup order")
                for a in run["warm"]:
                    mono, wall = chronology(a, mono, wall)
                    inspect(a["parts"], a["arm"], skus, mode, zone)
            same([a["arm"] for a in scene["arms"]], ARMS[j:] + ARMS[:j], "arm order")
            rows = {}
            for a in scene["arms"]:
                mono, wall = chronology(a, mono, wall)
                arm = a["arm"]
                rows[arm] = inspect(a["parts"], arm, skus, mode, zone)
                timings[arm].append(a["stop"] - a["start"])
                firsts[arm].append(min(x[1] for x in a["parts"]) - a["start"])
            ref = [x[0] for x in rows["serial"]]
            errors += sum(x["status"] == 400 for x in ref)
            affordable = [x["status"] == 201 and x["costs"][-1] <= 100000 for x in ref]
            eligible += sum(affordable)
            for a in scene["arms"]:
                arm = a["arm"]
                for k, (row, ret, delta) in enumerate(rows[arm]):
                    ok = row == ref[k]
                    exact[arm] += ok
                    if ok:
                        for idx, limit in enumerate(LIMITS):
                            if ret - a["start"] < limit * 1000000:
                                within[arm][idx] += 1
                                fits[arm][idx] += affordable[k]
                    if arm == "plain" and row["status"] == 201:
                        if row["costs"][-1] <= 100000:
                            naive_hits += affordable[k]
                            naive_wrong += not affordable[k]
                        if delta <= 100000:
                            delta_hits += affordable[k]
                            delta_wrong += not affordable[k]
    return {
        "stock_rejections": errors,
        "under_cap": eligible,
        "plain_total": [naive_hits, naive_wrong],
        "plain_difference": [delta_hits, delta_wrong],
        "arms": {
            k: {
                "all_ms": round(statistics.median(timings[k]) / 1e6, 3),
                "range_ms": [round(f(timings[k]) / 1e6, 3) for f in [min, max]],
                "first_ms": round(statistics.median(firsts[k]) / 1e6, 3),
                "exact": exact[k],
                "in_time": within[k],
                "under_cap_in_time": fits[k],
            }
            for k in ARMS
        },
    }


def verify():
    return audit(read())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", type=Path)
    args = parser.parse_args()
    trial = json.loads(args.fresh.read_bytes()) if args.fresh else read()
    print(json.dumps(audit(trial), indent=2))


if __name__ == "__main__":
    main()
