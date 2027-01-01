"""Reconstruct the isolated price revisions, notifications, ID changes and pixels."""

import json
from collections import Counter
from itertools import pairwise

from optional import catch_renew_revise_live as lab
from optional.catch_renew_clear import BINARIES, bounds, key, sha

RESULT_SHA = "29760612c68d2712b898711637fff2e06ae06e853d8ed441ec33c2ca2ddd39f9"
SOLD = {"stock", "stock_wait"}
PAUSED = {"parked", "removed", "stock_wait"}
METRICS = (
    "correct",
    "invalid",
    "late",
    "wrong",
    "unknown",
    "n",
    "pre_old",
    "wrong_first_100",
    "stale",
    "stale_span",
    "sold",
    "new_seen",
    "dropped",
    "missed",
    "kept",
    "queries",
    "shows",
    "closes",
    "same_id",
    "callback_on_current",
    "skipped",
)


def need(ok):
    if not ok:
        raise ValueError("Inconsistent revision evidence")


def expected_terms(scene, revision):
    available = revision == 1 or (revision == 2 and scene not in SOLD)
    price = 90000 if revision == 1 else 85000
    return [
        "OW-42",
        revision,
        int(available),
        100000,
        100000 - price,
        price if available else None,
    ]


def trace(scene, row):
    rule, method = row["policy"].split("_")
    need(rule in lab.RULES and method in lab.METHODS)
    timeline = [(100, 1)]
    if scene != "lost":
        timeline.append((800, 2))
    if scene != "plain":
        timeline.append(
            (1350, {"callback": "close", "parked": "close", "removed": 0}.get(scene, 1))
        )
    timeline.append((2900, "end"))
    version, active, first = -1, 0, None
    metrics = Counter()
    for e, (target, kind) in zip(row["events"], timeline, strict=True):
        start, end = e["at"], e["done"]
        need(target <= start <= end < target + 195)
        need(e["kind"] == kind and type(kind) is type(e["kind"]))
        calls = []
        cursor = start
        if isinstance(kind, str):
            need(e["signal"] is None and e["read"] is None)
            if kind == "end":
                if active:
                    calls.append(("close", active))
                active = 0
            elif rule in ("arrival", "newer") or (version, active) == (1, first):
                calls.append(("close", first))
                if first == active:
                    metrics["callback_on_current"] += 1
                    active = 0
        else:
            need(e["signal"] == expected_terms(scene, kind))
            source = kind
            if rule == "refresh":
                metrics["queries"] += 1
                t, truth = e["read"]
                need(start <= t <= end)
                cursor = t
                source = 1 if t < 800 else 2
                need(truth == expected_terms(scene, source))
            else:
                need(e["read"] is None)
            if source > version or rule == "arrival":
                version = source
                visible = expected_terms(scene, source)[2] == 1
                if active and (not visible or method == "repost"):
                    calls.append(("close", active))
                    active = 0
                if visible:
                    calls.append(("show", active, "old" if version == 1 else "new"))
        for call, expected in zip(e["calls"], calls, strict=True):
            action, a, b, ref, *detail = call
            need(cursor <= a <= b <= end and (action, ref) == expected[:2])
            cursor = b
            if action == "show":
                returned, label, ttl = detail
                need(
                    type(returned) is int
                    and returned > 0
                    and label == expected[-1]
                    and ttl == 3100 - a
                )
                if first is None:
                    first = returned
                metrics["same_id"] += returned == ref
                metrics["shows"] += 1
                active = returned
            else:
                need(not detail)
                metrics["closes"] += 1
        if not calls and kind != "end":
            metrics["skipped"] += 1
        need(e["state"] == [version, active])
    for field, target in (("pause", 600), ("resume", 1650)):
        if scene in PAUSED:
            a, b = row[field]
            need(target <= a <= b < target + 100)
        else:
            need(row[field] is None)
    for target, item in zip(lab.QUEUE_AT, row["queue"], strict=True):
        start, paused, shown, pending, end = item
        need(target <= start <= end < target + 135)
        need(shown in (0, 1) and type(pending) is int and 0 <= pending <= 3)
        need(paused == int(scene in PAUSED and 600 <= target < 1650))
    need(row["final"] == row["queue"][-1][1:4])
    return {
        k: metrics[k]
        for k in (
            "queries",
            "shows",
            "closes",
            "same_id",
            "callback_on_current",
            "skipped",
        )
    }


def pixels(row, templates, sold):
    need(
        len(templates) == 4
        and set(templates.values()) == {"old", "new", "blank", "wrong"}
        and all(map(key, templates))
    )
    times = []
    runs = []
    last = None
    by_label = Counter()
    for h, ts in row["frames"]:
        need(
            (key(h) or h == "read-gap")
            and h != last
            and ts
            and all(type(t) is int for t in ts)
        )
        label = templates.get(h, "unknown")
        times.extend(ts)
        runs.append((label, ts))
        by_label[label] += len(ts)
        last = h
    need(len(times) > 1)
    gaps = [b - a for a, b in pairwise(times)]
    need(min(gaps) > 0)

    def spans(labels, start, end):
        result = []
        for label, ts in runs:
            if label in labels:
                part = [t for t in ts if start <= t < end]
                if part:
                    result.append((part[0], part[-1]))
        return result

    stale_labels = {"old", "new"} if sold else {"old"}
    stale = spans(stale_labels, 900, 2900)
    new = spans({"new"}, 900, 2900)
    prices = spans({"old", "new"}, 0, 3251)
    old = spans({"old"}, 0, 800)
    active = spans({"old", "new", "blank", "wrong", "unknown"}, 900, 2900)
    initial = row["events"][0]["at"]
    valid = (
        times[0] < 0
        and times[-1] >= 3250
        and max(gaps) <= 80
        and runs[0][0] == "blank"
        and not by_label["unknown"]
        and not by_label["wrong"]
        and bool(active)
        and (not prices or prices[0][0] >= initial)
    )
    longest = max((b - a for a, b in new), default=0)
    kept = bool(new and active and new[-1][1] == active[-1][1]) and not sold
    seen = bool(new) and not sold
    return {
        "n": len(times),
        "gap": max(gaps),
        "unknown": by_label["unknown"],
        "wrong": by_label["wrong"],
        "late": bool(spans({"old", "new"}, 3100, times[-1] + 1)),
        "invalid": not valid,
        "pre_old": bool(old),
        "sold": sold,
        "wrong_first_100": bool(spans(stale_labels, 800, 900)),
        "stale": bool(stale),
        "stale_span": sum(b - a for a, b in stale),
        "new_seen": seen,
        "kept": kept,
        "dropped": seen and not kept,
        "missed": not seen and not sold,
        "new_span": longest,
        "correct": valid and not stale and (sold or (kept and longest >= 1000)),
        "first_new": new[0][0] if new else None,
    }


def summary(rows):
    result = {k: sum(r[k] for r in rows) for k in METRICS}
    return result | {
        # Post-hoc sensitivity: keep the primary definition, but also veto
        # any wrong price sampled in the 100 ms transition window.
        "no_grace": sum(r["correct"] and not r["wrong_first_100"] for r in rows),
        "trials": len(rows),
        "gap": max(r["gap"] for r in rows),
        "stale_ms": bounds(r["stale_span"] for r in rows if r["stale"]),
        "new_ms": bounds(r["new_span"] for r in rows if r["new_seen"]),
        "first_new": bounds(r["first_new"] for r in rows),
    }


def audit(doc):
    pins = BINARIES | {
        p: sha((lab.ROOT / p).read_bytes())
        for p in (
            "optional/catch_renew_revise_live.py",
            "optional/catch_renew_clear_live.py",
            "optional/native_display.py",
            "research/catch-renew-revise-plan.ko.md",
        )
    }
    need(
        doc["pins"] == pins
        and doc["renderer"].lower() == "dunst"
        and bool(doc["version"])
    )
    groups = {s: {k: [] for k in lab.POLICIES} for s in lab.SCENES}
    need(len(doc["templates"]) == 8)
    plan = [(rotation, s) for rotation in range(8) for s in lab.SCENES]
    for block, (rotation, scene) in zip(doc["blocks"], plan, strict=True):
        need(
            (block["rotation"], block["scene"]) == (rotation, scene)
            and len(block["rows"]) == 8
        )
        for lane, row in enumerate(block["rows"]):
            p = lab.POLICIES[(lane + rotation) % 8]
            need(row["policy"] == p)
            stats = trace(scene, row) | pixels(
                row, doc["templates"][lane], scene in SOLD
            )
            groups[scene][p].append(stats)
    return {
        "version": doc["version"],
        "overall": summary(
            [
                r
                for arms in groups.values()
                for samples in arms.values()
                for r in samples
            ]
        ),
        "by_scene": {
            s: {p: summary(rows) for p, rows in arms.items()}
            for s, arms in groups.items()
        },
        "by_policy": {
            p: summary([r for s in lab.SCENES for r in groups[s][p]])
            for p in lab.POLICIES
        },
    }


def verify():
    raw = lab.OUT.read_bytes()
    need(sha(raw) == RESULT_SHA)
    return audit(json.loads(raw))


if __name__ == "__main__":
    report = verify()
    print("Dunst", report["version"], report["overall"])
    for p, d in report["by_policy"].items():
        print(
            p,
            {
                k: d[k]
                for k in (
                    "correct",
                    "stale",
                    "stale_span",
                    "dropped",
                    "missed",
                    "kept",
                    "invalid",
                    "shows",
                    "closes",
                    "queries",
                )
            },
        )
    print("Per scene in policy order: retained, stale, correct, invalid")
    for s, arms in report["by_scene"].items():
        print(
            s,
            " ".join(
                "/".join(str(d[k]) for k in ("kept", "stale", "correct", "invalid"))
                for d in arms.values()
            ),
        )
