"""Reconstruct absolute-deadline evidence from isolated XWD samples. No GUI needed."""

import hashlib
import json
import re
from collections import Counter
from itertools import pairwise

from optional import catch_renew_clear_live as lab

RESULT_SHA = "62005bbe02ccfd60bfe0090601e88d4c2ff9b80c739f474305224387039e70fb"
BINARIES = {
    "artifacts/native-tools/tool/usr/bin/Xvfb": "4adf27968d6f78f329f88beb71cbd3d181fa2018850a95ae3716afae2ae236c9",
    "artifacts/native-tools/tool/usr/bin/dunst": "b39443b1c98c6078720882aa031cdbeda36bb8ff256156a229fc8c129d76215e",
}
GAP = 80
CATEGORIES = (
    "clean",
    "short",
    "suppressed",
    "missing",
    "first_late",
    "overrun",
    "reappeared",
    "boundary",
    "fragmented",
    "invalid",
)


def need(ok):
    if not ok:
        raise ValueError("Inconsistent clear measurement")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def key(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value)


def coverage(row, templates):
    need(len(templates) == 3 and set(templates.values()) == {"blank", "exact", "wrong"})
    need(all(map(key, templates)))
    times = []
    counts = Counter()
    runs = []
    gaps = []
    prev = None
    for value, points in row["frames"]:
        need((key(value) or value == "read-gap") and value != prev and points)
        need(all(type(x) is int for x in points))
        prev = value
        times.extend(points)
        label = templates.get(value, "unknown")
        counts[label] += len(points)
        runs.append((label, points))
    need(len(times) >= 2)
    gaps = [b - a for a, b in pairwise(times)]
    need(min(gaps) > 0)
    valid = (
        times[0] < 0
        and times[-1] >= lab.STOP
        and max(gaps) <= GAP
        and runs[0][0] == "blank"
        and not counts["unknown"]
        and not counts["wrong"]
    )
    exact = [x for s, x in runs if s == "exact"]
    pre = [[t for t in points if 0 <= t < lab.END] for points in exact]
    pre = [p for p in pre if p]
    late = [[t for t in points if t >= lab.END] for points in exact]
    late = [p for p in late if p]
    duration = max((p[-1] - p[0] for p in pre), default=0)
    first = exact[0][0] if exact else None
    last = exact[-1][-1] if exact else None
    blank = [t for s, x in runs if s == "blank" for t in x]
    cleared = next((t for t in blank if last is not None and t > last), None)
    if exact and (not row["sent"] or first < row["sent"][0]):
        valid = False
    if not valid:
        state = "invalid"
    elif not row["sent"]:
        state = "suppressed"
    elif not exact:
        state = "missing"
    elif not pre:
        state = "first_late"
    elif late:
        # Require positive evidence of a blank between pre- and post-deadline pixels.
        state = (
            "reappeared"
            if any(pre[-1][-1] < t < late[0][0] for t in blank)
            else "overrun"
        )
    elif cleared is None or cleared >= lab.END:
        state = "boundary"
    elif len(pre) > 1:
        state = "fragmented"
    elif duration < lab.MINIMUM:
        state = "short"
    else:
        state = "clean"
    return {
        "state": state,
        "n": len(times),
        "unknown": counts["unknown"],
        "wrong": counts["wrong"],
        "gap": max(gaps),
        "first": first,
        "last": last,
        "cleared": cleared,
        "pre_span": duration,
        "on_time": bool(pre),
        "post": bool(late),
        "post_span": sum(p[-1] - p[0] for p in late),
        "last_after": last - lab.END if late else None,
        "close_to_blank": cleared - row["close"][0]
        if cleared is not None and row.get("close")
        else None,
    }


def audit_row(r, scene, policy):
    need(r["policy"] == policy)
    sent = r["sent"]
    if sent:
        start, stop, ttl = sent
        need(all(type(x) is int for x in sent))
        need(
            lab.ASK <= start <= stop < lab.END
            and ttl == lab.timeout(policy, start)
            and ttl > 0
        )
    else:
        need(policy == "ready")
    need(bool(r["checks"]) == (policy == "ready"))
    last = -1
    for at, paused, displayed, waiting in r["checks"]:
        need(lab.ASK <= at < lab.END and at >= last)
        need(paused in (0, 1) and displayed == waiting == 0)
        last = at
    if policy == "ready" and sent:
        need(
            r["checks"][-1][1] == 0
            and last <= sent[0] <= lab.END - lab.GUARD - lab.MINIMUM
        )
    schedule = lab.close_time(policy)
    need(bool(r["close"]) == bool(schedule and sent))
    if r["close"]:
        a, b = r["close"]
        need(schedule <= a <= b <= lab.STOP and sent[1] <= a)
    for k, goal in [
        ("resume", lab.SCENES[scene]),
        ("pause", 1250 if scene == "return" else None),
    ]:
        need(bool(r[k]) == bool(goal))
        if goal:
            a, b = r[k]
            need(goal <= a <= b <= lab.STOP)
    for goal, (at, paused, displayed, waiting) in zip(
        lab.QUEUE_AT, r["queue"], strict=True
    ):
        need(goal <= at <= lab.STOP)
        need(all(type(x) is int and x in (0, 1) for x in (paused, displayed, waiting)))
        if scene == "free":
            need(paused == 0)
        elif at < r["resume"][0]:
            if scene != "return":
                need(paused == 1)
            elif at < r["pause"][0]:
                need(paused == 0)
            elif at > r["pause"][1]:
                need(paused == 1)
        elif at > r["resume"][1]:
            need(paused == 0)
    need(r["final"] in ([0, 0, 0], [0, 0, 1], [0, 1, 0]))


def bounds(items):
    values = [x for x in items if x is not None]
    return [min(values), max(values)] if values else [None, None]


def summary(rows):
    return {
        "n": len(rows),
        "counts": dict(Counter(row["state"] for row in rows)),
        "frames": sum(r["n"] for r in rows),
        "unknown": sum(r["unknown"] for r in rows),
        "wrong": sum(r["wrong"] for r in rows),
        "gap": max(r["gap"] for r in rows),
        "on_time": sum(r["on_time"] for r in rows),
        "post": sum(r["post"] for r in rows),
        **{
            k: bounds(r[k] for r in rows)
            for k in (
                "pre_span",
                "post_span",
                "first",
                "last",
                "last_after",
                "cleared",
                "close_to_blank",
            )
        },
    }


def audit(doc):
    pins = BINARIES | {
        p: sha((lab.ROOT / p).read_bytes())
        for p in (
            "optional/native_display.py",
            "optional/catch_renew_clear_live.py",
            "research/catch-renew-clear-plan.ko.md",
        )
    }
    need(
        doc["pins"] == pins
        and doc["renderer"].lower() == "dunst"
        and bool(doc["version"])
    )
    groups = {scene: {name: [] for name in lab.POLICIES} for scene in lab.SCENES}
    planned = [(i, scene) for i in range(6) for scene in lab.SCENES]
    need(len(doc["templates"]) == 6 and len(doc["blocks"]) == len(planned))
    for block, (rotation, scene) in zip(doc["blocks"], planned, strict=True):
        need((block["rotation"], block["scene"]) == (rotation, scene))
        need(len(block["rows"]) == 6)
        for lane, row in enumerate(block["rows"]):
            policy = lab.POLICIES[(lane + rotation) % 6]
            audit_row(row, scene, policy)
            stats = coverage(row, doc["templates"][lane])
            groups[scene][policy].append(stats)
    return {
        "version": doc["version"],
        "overall": summary(
            [r for arms in groups.values() for rows in arms.values() for r in rows]
        ),
        "by_scene": {
            scene: {p: summary(rows) for p, rows in arms.items()}
            for scene, arms in groups.items()
        },
        "by_policy": {
            p: summary([r for scene in lab.SCENES for r in groups[scene][p]])
            for p in lab.POLICIES
        },
    }


def verify():
    raw = lab.OUT.read_bytes()
    need(sha(raw) == RESULT_SHA)
    return audit(json.loads(raw))


if __name__ == "__main__":
    data = verify()
    print("Dunst", data["version"], data["overall"])
    for scene, arms in data["by_scene"].items():
        print(scene, {name: entry["counts"] for name, entry in arms.items()})
    for policy, entry in data["by_policy"].items():
        print(policy, entry["counts"], "post-deadline", entry["post"])
