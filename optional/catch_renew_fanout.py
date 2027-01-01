"""Replay measured cart fanout and independent post-display validation."""

import json
import re
from statistics import median

from . import catch_renew_runner as earlier

ROOT, need, sha = earlier.ROOT, earlier.need, earlier.sha
OUT = earlier.OUT.with_name("catch-renew-fanout.json")
PIN = "ceb407411962cde8e51ab08869549db247d198a6939d416a1f1749093380452c"
MODES = ("each", "pooled", "each_check", "pooled_check")
CASES = ("one", "two", "before", "after")
ZONES = ("63122", "04524")


def sources():
    names = [
        "tools/offerwatch_renew_fanout.py",
        "research/catch-renew-fanout-plan.ko.md",
        "optional/catch_renew_fanout_run.sh",
        "optional/catch_renew_fanout_live.py",
    ]
    return {**earlier.sources(), **{n: sha((ROOT / n).read_bytes()) for n in names}}


def capture(folders):
    trials = []
    for f in folders:
        d = json.loads((f / "trial.json").read_bytes())
        for c in d["cases"]:
            need(c == json.loads((f / (c["scene"] + ".json")).read_bytes()))
        trials.append(d)
    return {"inputs": sources(), "main": trials}


def analyze(case, mode, scene, head):
    two = scene == "two"
    drift = scene in ("before", "after")
    grouped = mode.startswith("pooled")
    checking = mode.endswith("_check")
    changed = checking and scene == "before"
    zones = ZONES if two else ZONES[:1]
    need(case["scene"] == scene and case["head"] == head)
    need(len(case["templates"]) == 16 and set(case["latest"]) == set(ZONES))
    need(len(case.get("states", [])) == 16 * checking)
    need(len(case["edits"]) == 3 + drift and len(case["lanes"]) == 16)
    begin, end = case["begin"], case["end"]
    check = case["check"]
    need(case["old"] <= begin <= case["quoted"] <= check[0] <= case["dispatch"] <= end)
    need(len(check) == (3 if checking else 1))
    if checking:
        need(
            check[0] <= check[1] <= case["dispatch"] and check[2] == head + 3 + changed
        )
    if drift:
        at = case["edits"][-1][0]
        if scene == "after":
            need(check[1 if checking else 0] <= at <= case["dispatch"])
        else:
            need(case["quoted"] <= at <= check[0])
    times = []
    for zone in ZONES:
        key, rows = earlier.agent.w.parse(case["latest"][zone])
        need(key == ["PocketLab", "CL-101", zone] and len(rows) == head + 3 + drift)
        need(all(r[0] == i and r[5] == r[1] + 30000 for i, r in enumerate(rows, 1)))
        times.append([r[1] for r in rows])
        need(
            [x[2:5] for x in rows[head : head + 3]]
            == [[95000, 4000, True], [100000, 4000, True], [96000, 4000, True]]
        )
        need(rows[head + 2][1] == case["old"])
        for row, (stamp, counts) in zip(rows[head:], case["edits"], strict=True):
            need(stamp <= row[1] and counts == [1, 1, 0])
        if drift:
            if scene == "before":
                need(rows[-1][1] <= check[0])
            need(
                rows[-1][2:5] == [96000, 4000 + int(zone == ZONES[0]), True]
                and rows[-1][1] <= case["dispatch"]
            )
    need(times[0] == times[1] and set(case["truth"]) == set(zones))
    for z, g in case["truth"].items():
        need(
            end <= g["begin"]
            and earlier.cart(g, [96000, 4000 + drift, 4000, 0], ZONES.index(z))
            == 100000 + drift
        )
    carts = case["carts"]
    need(len(carts) == (len(zones) if grouped else 16))
    last = begin
    for j, (z, g) in enumerate(carts):
        need(z == zones[j % len(zones)] and last <= g["begin"])
        need(earlier.cart(g, [96000, 4000, 4000, 0], ZONES.index(z)) == 100000)
        last = g["finish"]
        need(last <= case["quoted"])
    ages = []
    good = wrong = wrong_full = stamps = unknown = 0
    for i, r in enumerate(case["lanes"]):
        screen = case["templates"][(i + MODES.index(mode)) % 16]
        need(sorted(screen.values()) == ["blank", "expected", "item", "old", "wrong"])
        need(all(re.fullmatch("[a-f0-9]{64}", k) for k in screen))
        z = zones[i % len(zones)]
        need(r["zone"] == z and r["checked"] == carts[i % len(carts)][1]["finish"])
        if checking:
            need(case["states"][i] == ("skip" if changed else "queued"))
        spans, _, unclassified, bad, segments = earlier.frames(
            {**r, "received": case["dispatch"]}, begin, end
        )
        need(not bad)
        unknown += unclassified
        if changed:
            need(
                r["claim"] == "empty"
                and "send" not in r
                and not any(k in r for k in ("card", "ack", "done", "evidence"))
                and r["after"] == "empty"
                and segments == 0
            )
            continue
        need(
            r["claim"] == "claimed"
            and r["card"]
            == {
                "status": "ready",
                "revision": head + 3,
                "total": 100000,
                "sku": "CL-101",
                "currency": "KRW",
                "until": case["old"] + 30000,
            }
        )
        need(
            case["dispatch"]
            <= r["frames"][0][1][0]
            <= r["send"]
            <= r["close"]
            <= r["frames"][-1][1][-1]
            <= r["done"]
            <= end
        )
        ages.append(r["send"] - r["checked"])
        ack = r["ack"] == "confirmed"
        stamps += ack
        if ack:
            need(r["after"] == "empty" and r["evidence"][4] == head + 3)
            first, last_stamp, count, gap, _ = r["evidence"]
            need(
                r["send"] <= first < last_stamp <= r["close"]
                and count >= 8
                and last_stamp - first >= 1000
                and 0 < gap <= 150
            )
            if r["done"] < begin + 8000:
                need(r["evidence"][:4] in spans)
        wrong += int(drift and segments > 0)
        full = ack and segments == 1 and len(spans) == 1 and r["done"] < begin + 8000
        good += int(not drift and full)
        wrong_full += int(drift and full)
    return {
        "mode": mode,
        "scene": scene,
        "carts": len(carts),
        "reads": int(checking),
        "hit": good,
        "stale": wrong,
        "stale_full": wrong_full,
        "confirmed": stamps,
        "unknown": unknown,
        "age": median(ages) if ages else None,
        "quoted": case["quoted"] - begin,
        "elapsed": end - begin,
    }


def audit(record):
    need(record["inputs"] == sources() and len(record["main"]) == 4)
    summary = []
    for j, d in enumerate(record["main"]):
        need(
            d["index"] == j
            and d["app"] == sha(earlier.plan.package())
            and d["versions"]["woocommerce"] == "11.4.1"
        )
        need(
            d["initial"] == [1, 1, 0] and d["end"] == [0, 0, 0] and len(d["cases"]) == 4
        )
        head = 0
        prefix = {}
        for k, trial in enumerate(d["cases"]):
            summary.append(analyze(trial, MODES[j], CASES[(j + k) % 4], head))
            for zone, csv in trial["latest"].items():
                need(csv.startswith(prefix.get(zone, "")))
                prefix[zone] = csv
            head += len(trial["edits"])
    return summary


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


if __name__ == "__main__":
    print(json.dumps(verified()))
