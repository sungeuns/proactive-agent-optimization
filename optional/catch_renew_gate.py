"""Replay independent gate and screen observations without a display or SDK."""

import hashlib
import json
import re
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-gate.json"
PIN = "c4288e7523a0d1a5a9d12bf136f026808c2c4e88ffb2301a24bda208c6381522"
MODES = ("seen", "arm")
SCENES = ("normal", "blind", "crash", "paused", "brief", "short", "slow")
BINARIES = {
    "Xvfb": "4adf27968d6f78f329f88beb71cbd3d181fa2018850a95ae3716afae2ae236c9",
    "dunst": "b39443b1c98c6078720882aa031cdbeda36bb8ff256156a229fc8c129d76215e",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def need(value):
    if not value:
        raise ValueError("Inconsistent private gate trial")


def sources():
    files = [
        f"tools/offerwatch_renew_{name}.py"
        for name in ("show", "pocket", "pocket_demo", "postage", "landed")
    ]
    files += [
        "optional/catch_renew_gate_live.py",
        "optional/catch_renew_gate_run.sh",
        "optional/catch_renew_show_live.py",
        "optional/native_display.py",
        "research/catch-renew-gate-plan.ko.md",
    ]
    return {name: digest((ROOT / name).read_bytes()) for name in files}


def capture(folder):
    main = json.loads((folder / "trial.json").read_bytes())
    for row in main["cases"]:
        name = f"{row['turn']}-{row['scene']}.json"
        need(row == json.loads((folder / name).read_bytes()))
    return {"inputs": sources(), "main": main}


def token(key):
    return type(key) is str and re.fullmatch("[0-9a-f]{64}", key)


def trace(series, mapping):
    need(set(series) == {"frames", "uncertain"})
    ticks = {}
    prev = None
    for h, times in series["frames"]:
        need((h == "gap" or token(h)) and h != prev and type(times) is list and times)
        for t in times:
            need(type(t) is int and t >= 0 and t not in ticks)
            ticks[t] = h
        prev = h
    observed = list(ticks)
    need(observed and observed == sorted(observed))
    unresolved = set()
    last = -1
    for attempts, fixed in series["uncertain"]:
        need(len(attempts) == 3 and attempts[0][2] not in mapping)
        for a, b, h in attempts:
            need(type(a) is int and type(b) is int and last <= a <= b)
            need(h == "gap" if b - a > 4 else token(h))
            last = b
        repaired = (
            attempts[2][1] - attempts[0][0] <= 8
            and attempts[1][2] == attempts[2][2]
            and attempts[2][2] in mapping
        )
        need(fixed is repaired)
        _, t, h = attempts[-1 if fixed else 0]
        need(ticks[t] == h)
        if not fixed:
            unresolved.add(t)
    need(unresolved == {t for t, h in ticks.items() if h not in mapping})
    return [(t, mapping.get(h, "unknown")) for t, h in ticks.items()]


def spans(points):
    runs = []
    for t, label in points:
        if not runs or runs[-1][0] != label or t - runs[-1][2] > 150:
            runs.append([label, t, t])
        runs[-1][2] = t
    return runs


def outcome(points, end):
    times = [t for t, _ in points]
    need(
        times[0] < 100 and times[-1] >= end and points[0][1] == points[-1][1] == "blank"
    )
    gap = max(b - a for a, b in pairwise(times))
    runs = spans([(t, label) for t, label in points if t < end])
    target = [(a, b) for label, a, b in runs if label == "a"]
    enough = [(a, b) for a, b in target if b - a >= 1000]
    unknown = sum(label == "unknown" for _, label in points)
    invalid = bool(unknown or gap > 150)
    wrong = any(label in ("b", "won", "sku") for _, label in points)
    late = any(t >= end and label == "a" for t, label in points)
    return {
        "frames": len(points),
        "gap_ms": gap,
        "unknown": unknown,
        "invalid": int(invalid),
        "wrong": int(wrong),
        "late": int(late),
        "partial": len(target) - len(enough),
        "success": int(not invalid and not wrong and not late and len(enough) == 1),
        "duplicate": int(not invalid and len(enough) > 1),
        "miss": int(not invalid and not enough),
        "first": target[0][0] if target else None,
        "first_full": enough[0][0] if enough else None,
        "segments": target,
    }


def witness(data, mapping, reply, sent, end):
    need(set(data) == {"series", "samples", "receipt"})
    points = trace(data["series"], mapping)
    need(points[0] == (reply[0], reply[2]))
    tail = []
    for t, label in points[1:]:
        if label != "a" or (tail and t - tail[-1] > 150):
            tail = []
        if label == "a":
            tail.append(t)
    samples = data["samples"]
    need(len(samples) == len(tail))
    need(
        all(
            type(t) is int and abs(t - u) <= 12
            for t, u in zip(samples, tail, strict=True)
        )
    )
    gaps = [b - a for a, b in pairwise(samples)]
    need(all(0 < g <= 150 for g in gaps))
    valid = bool(samples and samples[-1] - samples[0] >= 1005)
    stamp = data["receipt"]
    if valid:
        need(sent and reply[3] and stamp and all(type(v) is int for v in stamp))
        t, revision, first, last, n, gap = stamp
        need(revision == 4 and first == samples[0] and last == samples[-1])
        need(sent[0] <= tail[0] <= tail[-1] <= t < end)
        need(n == len(samples) and gap == max(gaps))
        need(samples[-2] - samples[0] < 1005)
    else:
        need(stamp is None)
    return int(valid), len(points)


def lane(row, mode, scene, mapping):
    end = 2470 if scene == "short" else 3550
    need(
        set(row)
        == {"meter", "steps", "pending"} | ({"resume"} if scene == "paused" else set())
    )
    need(len(row["steps"]) == 2)
    truth = trace(row["meter"], mapping)
    result = outcome(truth, end)
    approved = sent = refused = killed = count = 0
    windows = []
    for i, step in enumerate(row["steps"]):
        state = step["state"]
        target = 1900 if i else 100
        start, request = step["start"], step["request"]
        need(
            type(start) is int
            and type(request) is int
            and target <= start <= request < target + 200
        )
        expected = "late" if end - start <= 1000 else "empty" if approved else "claimed"
        need(state == expected)
        fields = {"start", "state", "request", "exit"}
        if state != "claimed":
            need(set(step) == fields and step["exit"] == 0)
            continue
        missing = not i and scene in ("blind", "short")
        crash = not i and scene == "crash"
        slow = not i and scene == "slow"
        reply = step.get("reply")
        if missing:
            need(reply is None and step["exit"] is None)
        else:
            fields.add("reply")
            ready, arrived, label, live = reply
            need(request + (200 if slow else 0) <= ready <= arrived < end)
            need(label in ("a", "blank", "unknown") and type(live) is bool)
        accepted = bool(
            reply and reply[3] and reply[2] == "blank" and reply[1] - request <= 120
        )
        post = step.get("sent")
        if mode == "seen" or accepted:
            need(post and "closed" in step)
            fields.update(("sent", "closed"))
            before, after, ref = post
            need(
                type(ref) is int and ref > 0 and request <= before <= after < end - 1000
            )
            if mode == "arm":
                need(reply[1] <= before <= request + 130)
            when = 3310 if i else 485 if scene == "brief" else 1460
            need(after < when <= step["closed"] < min(end, when + 180))
            if scene == "paused" and not i:
                need(step["closed"] < 1700 <= row["resume"] < 1900)
            windows.append((before, step["closed"]))
            sent += 1
        else:
            fields.add("release")
            need(
                mode == "arm"
                and "release" in step
                and request + 120 <= step["release"] <= request + 300
            )
            refused += 1
        if crash:
            fields.add("kill")
            need(step["exit"] == -9 and post and reply)
            stop = max(post[1], reply[1])
            need(stop <= step["kill"] <= stop + 150)
            killed += 1
        elif not missing:
            fields.add("observer")
            need(step["exit"] == 0)
            checked, frames = witness(step["observer"], mapping, reply, post, end)
            if checked:
                _, _, first, last, _, _ = step["observer"]["receipt"]
                need(
                    any(
                        a - 50 <= first <= last <= b + 50 for a, b in result["segments"]
                    )
                )
            approved += checked
            count += frames
        need(set(step) == fields)
    for a, b in result["segments"]:
        need(any(x <= a <= b <= y + 150 for x, y in windows))
    need(approved <= 1 and row["pending"] == (None if approved else 4))
    return result | {
        "sent": sent,
        "confirmed": approved,
        "declined": refused,
        "kills": killed,
        "pending": int(row["pending"] == 4),
        "observer_frames": count,
        "uncertain": len(row["meter"]["uncertain"]),
    }


def audit(record):
    need(set(record) == {"inputs", "main"} and record["inputs"] == sources())
    main = record["main"]
    need(main["binaries"] == BINARIES and len(main["screens"]) == 2)
    for mapping in main["screens"]:
        need(
            sorted(mapping.values()) == ["a", "b", "blank", "sku", "won"]
            and all(map(token, mapping))
        )
    need(len(main["cases"]) == 4 * len(SCENES))
    rows = []
    for n, c in enumerate(main["cases"]):
        turn, j = divmod(n, len(SCENES))
        scene = SCENES[(j + 2 * turn) % len(SCENES)]
        need(c["turn"] == turn and c["scene"] == scene and set(c["by"]) == set(MODES))
        by = {
            mode: lane(c["by"][mode], mode, scene, main["screens"][(turn + i) % 2])
            for i, mode in enumerate(MODES)
        }
        rows.append({"turn": turn, "scene": scene, "by": by})
    return rows


def totals(rows):
    fields = (
        "sent",
        "confirmed",
        "success",
        "duplicate",
        "miss",
        "partial",
        "wrong",
        "late",
        "pending",
        "declined",
        "kills",
        "frames",
        "observer_frames",
        "unknown",
        "uncertain",
        "invalid",
    )
    return {
        mode: {k: sum(r["by"][mode][k] for r in rows) for k in fields} for mode in MODES
    }


def verified():
    raw = OUT.read_bytes()
    need(digest(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(json.dumps(totals(verified()), sort_keys=True))
