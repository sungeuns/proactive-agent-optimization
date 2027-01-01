"""Reconstruct notification intervals from a fixed, private Xvfb experiment."""

import json
import re

from . import catch_renew_pocket as prior
from .catch_renew_show_live import POLICIES, SCENES

ROOT, sha, need = prior.ROOT, prior.sha, prior.need
OUT = prior.OUT.with_name("catch-renew-show.json")
PIN = "e6eebad82b175f0d008b30530d06a9caf86c321ab071ccc5f953130951b99821"


def sources():
    files = [
        "tools/offerwatch_renew_" + mod + ".py"
        for mod in ("show", "pocket", "pocket_demo", "postage", "landed")
    ]
    files += [
        "optional/catch_renew_show_live.py",
        "optional/catch_renew_show_run.sh",
        "optional/native_display.py",
        "research/catch-renew-show-plan.ko.md",
    ]
    return {name: sha((ROOT / name).read_bytes()) for name in files}


def capture(folder):
    main = json.loads((folder / "trial.json").read_bytes())
    for c in main["cases"]:
        need(c == json.loads((folder / f"{c['turn']}-{c['scene']}.json").read_bytes()))
    return {"inputs": sources(), "main": main}


def intervals(frames, end):
    # A change of pixels OR a long gap breaks continuity.
    runs = []
    last = -1
    unknown = count = 0
    need(frames[0][0] == frames[-1][0] == "blank" and frames[0][1][0] < 100)
    for label, points in frames:
        need(label in ("a", "b", "won", "sku", "unknown", "blank") and points)
        start = True
        for t in points:
            need(type(t) is int and last < t)
            count += 1
            unknown += label == "unknown"
            if t < end and label != "blank":
                if start or t - last > 150:
                    runs.append([label, t, t, 1, 0])
                else:
                    runs[-1][2] = t
                    runs[-1][3] += 1
                    runs[-1][4] = max(runs[-1][4], t - last)
            start = False
            last = t
    need(last >= end)
    return runs, count, unknown


def lane(scene, mode, r):
    late = scene == "late"
    changed = scene in ("renew", "revoke")
    end = 2470 if late else 3550
    target = {"renew": "b", "revoke": None}.get(scene, "a")
    need(("change" in r) == changed)
    change = r.get("change")
    if changed:
        need(485 <= change < 750)
    runs, count, unknown = intervals(r["frames"], end)
    need(len(r["commands"]) == 2)
    sent = {}
    commits = []
    for i, (status, log) in enumerate(r["commands"]):
        killed = not i and scene in ("before", "after", "late")
        need(status == (-9 if killed else 0))
        start = log[0][0]
        need((1900 if i else 100) <= start < (2200 if i else 400))
        if late and i:
            need(log == [[start, "late"]] and end - start <= 1000)
            continue
        _, action, state, rev = log[0]
        need(action == "start")
        if i and state == "empty":
            need(rev is None and len(log) == 1)
            continue
        need(state == ("claimed" if mode == "seen" else "ready"))
        need(rev == (6 if i and scene == "renew" else 4))
        if killed and scene != "after":
            need(len(log) == 1)
            continue
        t, op, ref = log[1]
        need(start <= t < end and op == "sent" and type(ref) is int and ref > 0)
        sent[i] = (t, ref)
        if mode in ("reply", "timer") and not killed:
            when, op, result = log[2]
            need(len(log) == 3 and op == "commit" and type(result) is bool)
            need(t + (1030 if mode == "timer" else 0) <= when < end)
            need(result is (not changed or i == 1 or when < change))
            commits.append([when, result])
        else:
            need(len(log) == 2)
    need([x[0] for x in r["closed"]] == list(sent))
    for i, t, ref in r["closed"]:
        need(sent[i][1] == ref and sent[i][0] <= t < end)
    valid = []
    short = wrong = withdrawn = 0
    for label, a, b, _, _ in runs:
        if label == "unknown":
            continue
        if label == "a" and changed and a < change:
            withdrawn += b > change + 150
            continue
        if label != target or (label == "b" and a < change):
            wrong += 1
            withdrawn += int(label == "a" and changed)
        elif b - a >= 1000:
            valid.append((a, b))
        else:
            short += 1
    approvals = r["approvals"]
    need(len(approvals) <= int(mode == "seen"))
    for t, label, status, duration, n in approvals:
        need(
            label == target
            and status == "confirmed"
            and 1000 <= duration
            and n >= 8
            and t < end
        )
        need(
            any(
                lab == label
                and start + 1000 <= t <= stop + 30
                and start + duration <= t + 10
                and n <= size
                for lab, start, stop, size, _ in runs
            )
        )
        need(scene != "blind" or t > 2900)
    need(r["pending"] == (4 if late and mode != "take" else None))
    return {
        "runs": runs,
        "samples": count,
        "unknown": unknown,
        "sent": len(sent),
        "ack": approvals[0][0] if approvals else None,
        "commits": commits,
        "change": change,
        "success": int(len(valid) == 1 and not wrong and not withdrawn),
        "miss": int(target is not None and not valid),
        "duplicate": int(len(valid) > 1),
        "lost": int(target is not None and not valid and r["pending"] is None),
        "partial": short,
        "wrong": wrong,
        "withdrawn": withdrawn,
        "pending": r["pending"],
    }


def audit(record):
    need(record["inputs"] == sources())
    main = record["main"]
    need(len(main["screens"]) == 4)
    for screen in main["screens"]:
        need(sorted(screen.values()) == ["a", "b", "blank", "sku", "won"])
        need(all(re.fullmatch("[a-f0-9]{64}", key) for key in screen))
    rows = []
    need(len(main["cases"]) == 4 * len(SCENES))
    for j, c in enumerate(main["cases"]):
        turn, index = divmod(j, len(SCENES))
        scene = SCENES[(index + 2 * turn) % len(SCENES)]
        need(
            c["scene"] == scene and c["turn"] == turn and set(c["by"]) == set(POLICIES)
        )
        rows.append(
            {
                "turn": turn,
                "scene": scene,
                "by": {m: lane(scene, m, c["by"][m]) for m in POLICIES},
            }
        )
    return rows


def totals(rows):
    keys = (
        "samples",
        "unknown",
        "sent",
        "success",
        "miss",
        "duplicate",
        "lost",
        "partial",
        "wrong",
        "withdrawn",
    )
    return {m: {k: sum(r["by"][m][k] for r in rows) for k in keys} for m in POLICIES}


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


if __name__ == "__main__":
    print(totals(verified()))
