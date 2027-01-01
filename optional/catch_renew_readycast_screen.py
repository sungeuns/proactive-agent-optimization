"""Verify queue delay, calibrated pixel continuity, deadline and revocation traces."""

import argparse
import json
import re
from hashlib import sha256
from statistics import median

from . import catch_renew_readycast_screen_capture as capture
from . import catch_renew_readycast_screen_live as live

PIN = "174c66a8eac83659aada83df457135407ddfffe5c83b1cde3d3a31c5fd52901f"
US = 1000
READS = ("priority", "idle")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def verify_calibration(templates):
    labels = ["blank", "busy", "wrongA", "wrongB", "wrongC", *live.LABELS]
    need(len(templates) == len(live.MODES), "desk count")
    for table in templates:
        need(
            sorted(table.values()) == sorted(labels) and table == templates[0],
            "unverified row",
        )
        need(
            all(re.fullmatch("[a-f0-9]{64}", key) for key in table), "frame fingerprint"
        )


def calls(mode, scene, events):
    block, deadline, revoked = live.SCENES[scene]
    result = {k: 0 for k in ("new", "edit", "close", "poll")}
    end = -90000
    refs = {}
    ack = {}
    top = None
    ready = False
    blocker = []
    for before, after, op, *args in events:
        need(end <= before <= after < 2500000, "call order")
        end = after
        if op == "poll":
            need(
                mode in READS
                and len(args) == 3
                and all(type(v) is int and v >= 0 for v in args),
                "poll",
            )
            ready = not any(args)
            result[op] += 1
            continue
        label, key = args
        need(type(key) is int and key > 0, "notification identity")
        if label == "busy":
            blocker.append((op, before, key))
            continue
        need(not blocker or key != blocker[0][2], "external notification modified")
        need(op in ("new", "edit", "close"), "call")
        result[op] += 1
        if op == "close":
            need(
                key in refs
                and (label == refs[key] or (label == "panel" and top == key)),
                "other close",
            )
            del refs[key]
            continue
        need(label in live.LABELS, "unknown product")
        if op == "new":
            need(key not in refs and (mode not in READS or ready), "unavailable slot")
            ready = False
            if mode in ("fifo", "priority"):
                need(len(label) == 1, "single lane")
            else:
                need(not refs, "duplicate panel")
            top = key
        else:
            need(
                mode not in ("fifo", "priority") and key == top and key in refs,
                "replacement",
            )
        for k in label:
            cutoff = 400 if revoked and k == "B" else deadline if k == "C" else 2400
            need(live.ARRIVAL[k] * US <= before < cutoff * US, "not eligible")
            if k in ack:
                need(k in refs.get(key, ""), "resubmitted")
            need(after < cutoff * US, "call completed past cutoff")
            ack.setdefault(k, after)
        refs[key] = label
    need(not refs, "unclosed item")
    if block:
        need(
            len(blocker) == 2
            and blocker[0][0] == "new"
            and blocker[0][1] < 0
            and blocker[1][0] == "close"
            and block * US <= blocker[1][1] < (block + 100) * US
            and blocker[0][2] == blocker[1][2],
            "external slot",
        )
    else:
        need(not blocker, "unexpected blocker")
    if mode not in READS:
        need(list(ack) == list(live.ARRIVAL), "incomplete submission")
    return result, ack


def exposure(frames, sku, cutoff, ack):
    """A matched run is bounded by the end of its first read and start of its last."""
    first = start = prev = None
    run = late = over = 0
    for a, b, label in frames:
        if label not in live.LABELS or sku not in label or b - a > 50000:
            start = None
            continue
        need(ack is not None and ack <= a, "unsubmitted pixels")
        if a >= cutoff:
            late += 1
            over = max(over, a - cutoff)
        if b >= cutoff:
            continue
        if first is None:
            first = a
        if start is None or b - prev > 50000:
            start = b
        run = max(run, a - start)
        prev = a
    return {"ack": ack, "first": first, "run": run, "late": late, "over": over}


def one(scene, mode, lane):
    block, deadline, revoked = live.SCENES[scene]
    need(set(lane) == {"events", "frames"}, "lane")
    costs, ack = calls(mode, scene, lane["events"])
    frames = lane["frames"]
    last = -90000
    unknown = gap = 0
    for tick, (a, b, label) in zip(live.TICKS, frames, strict=True):
        need(
            type(a) is int and type(b) is int and last <= a <= b and a >= tick * US,
            "sample time",
        )
        need(label in (*live.LABELS, "blank", "unknown", "busy"), "unmatched price")
        if label == "busy":
            need(block and a < (block + 100) * US, "other app")
        unknown += int(label == "unknown")
        if last >= 0:
            gap = max(gap, b - last)
        last = a
    need(frames[-1][-1] == "blank", "dirty screen")
    need(frames[0][-1] == ("busy" if block else "blank"), "no control")
    rows = {}
    for sku in live.ARRIVAL:
        cutoff = deadline if sku == "C" else 400 if sku == "B" and revoked else 2400
        rows[sku] = exposure(frames, sku, cutoff * US, ack.get(sku))
    return {
        "scene": scene,
        "unknown": unknown,
        "gap": gap,
        "calls": costs,
        "rows": rows,
    }


def totals(trials):
    valid = []
    arrivals = []
    revoked = []
    by_scene = {}
    for trial in trials:
        scene = trial["scene"]
        here = by_scene.setdefault(scene, [0, 0, 0])
        for key, r in trial["rows"].items():
            if key == "B" and live.SCENES[scene][2]:
                revoked.append(r)
                continue
            valid.append(r)
            arrivals.append(live.ARRIVAL[key] * US)
            here[0] += int(r["run"] >= 500000)
            here[1] += 1
            here[2] += int(key == "C" and r["run"] >= 500000)
    waits = [v["first"] - v["ack"] for v in valid if v["first"] is not None]
    delays = {
        key: [
            v[key] - a
            for a, v in zip(arrivals, valid, strict=True)
            if v[key] is not None
        ]
        for key in ("ack", "first")
    }
    return {
        "fromArrivalUs": {
            key: [median(times), max(times)] if times else []
            for key, times in delays.items()
        },
        "beforeMs": {
            key: {
                str(ms): sum(delay < ms * US for delay in times)
                for ms in (100, 250, 500)
            }
            for key, times in delays.items()
        },
        "valid": len(valid),
        "ack": sum(r["ack"] is not None for r in valid),
        "missedAfterAck": sum(
            r["ack"] is not None and r["first"] is None for r in valid
        ),
        "waitUs": [median(waits), max(waits)] if waits else [],
        "sensitivity": {
            str(ms): sum(r["run"] >= ms * US for r in valid) for ms in (300, 500, 600)
        },
        "late": sum(r["late"] for r in valid),
        "afterRevoke": sum(r["late"] for r in revoked),
        "maxRevokedUs": max(r["over"] for r in revoked),
        "unknown": sum(t["unknown"] for t in trials),
        "maxGapUs": max(t["gap"] for t in trials),
        "calls": {
            k: sum(t["calls"][k] for t in trials)
            for k in ("new", "edit", "close", "poll")
        },
        "byScene": by_scene,
    }


def audit(doc):
    need(
        set(doc) == {"sources", "dunst", "templates", "trials"}
        and doc["sources"] == capture.sources(),
        "source mismatch",
    )
    need(
        len(doc["dunst"]) == len(live.MODES) and len(set(doc["dunst"])) == 1,
        "mixed Dunst versions",
    )
    verify_calibration(doc["templates"])
    data = {k: [] for k in live.MODES}
    schedule = ((i, k) for i in range(3) for k in live.SCENES)
    for (rep, scene), trial in zip(schedule, doc["trials"], strict=True):
        need(
            set(trial) == {"scene", "rep", "lanes"}
            and (trial["rep"], trial["scene"]) == (rep, scene),
            "trial order",
        )
        need(set(trial["lanes"]) == set(live.MODES), "missing mode")
        for mode, lane in trial["lanes"].items():
            data[mode].append(one(scene, mode, lane))
    return {mode: totals(trials) for mode, trials in data.items()}


def compute():
    raw = capture.OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN, "pinned capture mismatch")
    return audit(json.loads(raw))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument(
        "--capture", action="store_true", help="Collect one new artifact when absent"
    )
    group.add_argument(
        "--replay",
        action="store_true",
        help="Run virtual displays once without replacing evidence",
    )
    args = p.parse_args()
    if args.capture or args.replay:
        if args.capture and capture.OUT.exists():
            raise FileExistsError("record already exists")
        doc = capture.measure()
        result = audit(doc)
        if args.capture:
            print(capture.record(doc))
    else:
        result = compute()
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
