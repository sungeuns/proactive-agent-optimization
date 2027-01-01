"""Audit each browser wake, authorization, private request, and isolated frame."""

import json
from collections import Counter
from pathlib import Path

from pilot.display import grade

from .woo import floor_trial as p
from .woo.prices import require

SECOND = p.RESULT.with_name("floor-repeat.json")
ROOT = Path(__file__).resolve().parents[1]


def screen(samples, eligible):
    labels = {"off": "blank", "exact": "exact", "other": "unknown"}
    trace = []
    for t, count, state in samples:
        require(
            type(count) is int and count in (0, 1) and state in labels,
            "Unexpected screen",
        )
        trace.append([t, labels[state]])
    result = grade(samples=trace, start=0, end=p.SPAN, eligible=eligible, max_gap=100)
    seen = [t for t, _, state in samples if state == "exact"]
    flags = result["flags"][:]
    if seen and not any(c and state == "exact" for _, c, state in samples):
        flags.append("unconfirmed_by_daemon")
    if not seen and any(c for _, c, _ in samples):
        flags.append("unclassified_notification")
    return {
        "first": seen[0] if seen else None,
        "last": seen[-1] if seen else None,
        "outcome": result["outcome"],
        "flags": flags,
        "frames": len(samples),
    }


def expected(label, mode, phase, free):
    if mode == "last" and not phase:
        return "wait"
    missing = label == "incomplete" or (label == "old_table" and phase)
    unfamiliar = label.startswith("layout") and mode == "html"
    override = phase and (
        mode == "audit" or mode == "guard" and label in ("old_both", "away")
    )
    direct = mode in ("first", "twice", "last")
    alleged = free and not (phase and label in ("old_both", "new_wrong"))
    if direct or missing or unfamiliar or override or alleged:
        return "sent" if free else "declined"
    return "skip"


def check_lane(row, label, mode, truth):
    devices = row["views"][mode]
    watch = devices["watch"]
    calls = [r for r in row["requests"] if r["mode"] == mode]
    require(not devices["notes"] and not devices["alarms"], "Pending notice or wake")
    offset = p.STEP_MS + (14000 if label == "away" else 0)
    require(
        watch["at"] == [0, offset]
        and watch["mode"] == mode
        and watch["span"] == p.SPAN
        and len(watch["events"]) == 2,
        "Wrong test",
    )
    stopped = label == "stop"
    left = 0 if stopped else 2 if mode == "twice" else 1
    sent = False
    items = []
    for i, free in enumerate(truth):
        window = row["phases"][i]
        e = watch["events"][i]
        origin = watch["at"][i]
        a = [x for x in calls if x["phase"] == i]
        result = screen(window["frames"][mode], free and not stopped)
        action = None
        if stopped or sent or left == 0:
            require(not a and not e, "Late, revoked or duplicate work")
        elif label == "away" and not i:
            require(
                not a and (not e or e["action"] == "expired" and e["at"] >= p.SPAN),
                "Expired read",
            )
            action = "expired"
        else:
            action = expected(label, mode, i, free)
            require(
                e
                and e["action"] == action
                and e["rev"] == (1 if label == "old_both" else i + 1),
                f"{label} {mode} phase {i} action {action}",
            )
            require(
                a
                and a[0]["op"] == "public"
                and 0 <= e["at"] - origin <= a[0]["start"] <= a[0]["end"] < p.SPAN,
                "No fresh read",
            )
            article = p.document(label, i, mode, 1_800_000_000_000, window["due"])
            require(a[0]["length"] == len(p.lab.canonical(article)), "Public payload")
            if action in ("sent", "declined"):
                require(
                    len(a) == 2
                    and a[1]["op"] == "private"
                    and a[1]["due"] == window["due"]
                    and a[1]["callbacks"] == 5
                    and 650 < a[1]["http"] < 800,
                    "Different amount",
                )
                b = a[1]
                require(
                    a[0]["end"]
                    <= e["request"] - origin
                    <= b["start"]
                    <= b["end"]
                    <= e["reply"] - origin
                    < p.SPAN,
                    "Quote out of window",
                )
                left -= 1
                if action == "sent":
                    require(
                        free
                        and e["reply"] <= e["sent"] < watch["clear"] < origin + p.SPAN,
                        "Invalid alert",
                    )
                    sent = True
            else:
                require(len(a) == 1 and "request" not in e, "Unexpected private check")
        require(
            (
                result["first"] is None
                or action == "sent"
                and result["first"] >= e["reply"] - origin
            ),
            "Unexpected screen content",
        )
        items.append(
            result
            | {
                "step": action,
                "wake": None if not e else e["at"] - origin,
                "cold": bool(e and e["otherWorker"]),
            }
        )
    require(
        watch["left"] == left
        and watch["status"] == ("stopped" if stopped else "sent" if sent else "done"),
        "Wrong remaining budget",
    )
    found = [i for i, r in enumerate(items) if r["outcome"] == "hit"]
    eligible = any(truth) and not stopped
    unknown = any(r["flags"] for r in items)
    require(len(found) <= 1, "Multiple alerts")
    return {
        "eligible": eligible,
        "confirmed": bool(found) and not unknown,
        "missed_first": bool(
            eligible and (not found or found[0] != truth.index(True) or unknown)
        ),
        "unknown": unknown,
        "public": sum(c["op"] == "public" for c in calls),
        "private": sum(c["op"] == "private" for c in calls),
        "phases": items,
    }


def audit(data):
    require(
        set(data) == {"versions", "chromium", "rows", "orders", "quotes", "resumed"}
        and data["orders"] == 0
        and data["versions"]["woocommerce"] == "11.4.1",
        "Wrong store",
    )
    require(
        set(data["chromium"]) == set(p.MODES)
        and set(data["chromium"].values()) == {"151.0.7922.34"},
        "Browser versions",
    )
    out = []
    for row, (label, a, b) in zip(data["rows"], p.CASES, strict=True):
        require(
            row["case"] == label and set(row["views"]) == set(p.MODES),
            "Browser experiment order",
        )
        require(
            all(r["mode"] in p.MODES and r["phase"] in (0, 1) for r in row["requests"]),
            "Unaudited call",
        )
        for ph, free in zip(row["phases"], (a, b), strict=True):
            require(
                ph["set"] < ph["ready"] < 0
                and ph["due"] == (90000 if free else 105000)
                and set(ph["frames"]) == set(p.MODES),
                "Store truth",
            )
        out.append(
            {
                "label": label,
                "by": {mode: check_lane(row, label, mode, (a, b)) for mode in p.MODES},
            }
        )
    require(
        data["quotes"]
        == sum(r["private"] for event in out for r in event["by"].values()),
        "Missing queries",
    )
    return out


def read():
    return [audit(json.loads(path.read_bytes())) for path in (p.RESULT, SECOND)]


def stats(rows):
    totals = {}
    for mode in p.MODES:
        t = Counter()
        for r in rows:
            lane = r["by"][mode]
            for k, v in lane.items():
                if k != "phases":
                    t[k] += v
            for slot in lane["phases"]:
                t["samples"] += slot["frames"]
                for flag in slot["flags"]:
                    t[flag] += 1
        totals[mode] = dict(t)
    return totals


if __name__ == "__main__":
    for i, rows in enumerate(read(), 1):
        print("Run", i)
        for method, values in stats(rows).items():
            print(method, values)
