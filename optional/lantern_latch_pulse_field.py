"""Replay seller and enrollment-day cohorts. Count delivery attempts, rows and checks."""

import argparse
import gzip
import hashlib
import json
from collections import defaultdict
from itertools import groupby

from . import lantern_latch_receipt_wake as wake
from . import lantern_tag_panel as daily
from . import patrol_history as raw

OUT = wake.OUT.with_name("lantern-latch-pulse-field.json")
PLAN = wake.PLAN.with_name("lantern-latch-pulse-field-plan.ko.md")
PLAN_SHA = "4df638adf05b19b66c5819e11af7f14f3ea0c32f3adb3f6932ef25e17de073ea"
PIN = "72cc7957409b69c547326d527381ecb28c40a9b39b5707ee9b05e89c9eac11b3"
SIZES = {
    "1": (1, 1),
    "2-4": (2, 4),
    "5-9": (5, 9),
    "10-49": (10, 49),
    "50+": (50, None),
}
LOST = wake.LOSSES["lost_8_14"]
CASES = {
    "perfect": (frozenset(), frozenset()),
    "push_8_14": (LOST, frozenset()),
    "both_8_14": (LOST, LOST),
}
MODES = (
    "item",
    "snapshot",
    "weekly_snapshot",
    "delta",
    "weekly_delta",
    "fall",
    "fall_weekly",
    "pulse",
)
BASE = ("groups", "watches", "episodes", "changes")
COUNTS = (
    "push",
    "push_empty",
    "push_failed",
    "get",
    "get_failed",
    "gap_get",
    "attempts",
    "received",
    "empty",
    "rows",
    "checks",
    "first",
    "delayed",
    "missed",
    "lag_days",
)


def need(condition):
    if not condition:
        raise ValueError("Inconsistent seller delivery replay")


def fits(size, limits):
    lo, hi = limits
    return size >= lo and (hi is None or size <= hi)


def empty():
    return dict.fromkeys(BASE, 0) | {
        "scenarios": {
            case: {mode: dict.fromkeys(COUNTS, 0) for mode in MODES} for case in CASES
        }
    }


def combined(parts):
    total = empty()
    for part in parts:
        for key in BASE:
            total[key] += part[key]
        for case, modes in part["scenarios"].items():
            for name, stats in modes.items():
                dst = total["scenarios"][case][name]
                for key in COUNTS:
                    dst[key] += stats[key]
    return total


def send(row, kind, lost, count=1, *, blank=False):
    row[kind] += count
    row["attempts"] += count
    if blank:
        need(kind == "push")
        row["push_empty"] += count
    if lost:
        row[kind + "_failed"] += count
    else:
        row["received"] += count
    return not lost


def observe(row, found, day, item, origin):
    row["checks"] += 1
    if origin is not None and (item, origin) not in found:
        found.add((item, origin))
        row["first" if day == origin else "delayed"] += 1
        row["lag_days"] += day - origin


def snapshot(row, totals, caps, truth, down, days, individual):
    last = 0
    found = set()
    n = len(totals)
    for day in days:
        if send(row, "get", day in down, n if individual else 1):
            row["rows"] += n
            for item, values in enumerate(totals):
                # A prior eligible price hides exits and reentry in a gap.
                entry = truth[item].get(day) if values[last] > caps[item] else None
                observe(row, found, day, item, entry)
            last = day
    return len(found)


def falls(row, totals, truth, lost, down, weekly):
    found = set()
    for item, values in enumerate(totals):
        for day in range(1, 22):
            arrived = values[day] < values[day - 1] and send(row, "push", day in lost)
            if not arrived and weekly and day in wake.WEEK:
                arrived = send(row, "get", day in down)
            if arrived:
                row["rows"] += 1
                observe(row, found, day, item, truth[item].get(day))
    return len(found)


def changes(row, moves, caps, truth, lost, down, days, pulse):
    """Read every event since the cursor. Score only the live episode at receipt."""
    cursor = 0
    found = set()
    current = {}
    for day in days:
        if pulse and send(row, "push", day in lost, blank=not moves[day]):
            row["empty"] += int(not moves[day])
            if cursor + 1 < day:
                # The received announcement covers today only. Request the hole.
                row["gap_get"] += 1
                need(send(row, "get", day in down))
                row["empty"] += int(not any(moves[cursor + 1 : day]))
        else:
            if not send(row, "get", day in down):
                continue
            row["empty"] += int(not any(moves[cursor + 1 : day + 1]))
        touched = set()
        for stamp in range(cursor + 1, day + 1):
            for item, total in moves[stamp]:
                row["rows"] += 1
                touched.add(item)
                if total <= caps[item]:
                    current.setdefault(item, stamp)
                else:
                    current.pop(item, None)
        for item in touched:
            need(current.get(item) == truth[item].get(day))
            observe(row, found, day, item, current.get(item))
        cursor = day
    need(cursor == 21)
    return len(found)


def record(group, tracks):
    need(tracks and all(len(track) == 22 for track in tracks))
    totals = [list(map(sum, track)) for track in tracks]
    caps = [t[0] * 95 // 100 for t in totals]
    need(all(c > 0 for c in caps))
    truth = []
    moves = [[] for _ in range(22)]
    episodes = 0
    for item, values in enumerate(totals):
        actual = {}
        for day in range(1, 22):
            if values[day] != values[day - 1]:
                moves[day].append((item, values[day]))
            if values[day] <= caps[item]:
                actual[day] = actual.get(day - 1, day)
                episodes += actual[day] == day
        if actual:
            need(actual == dict(wake.field.recover(values, caps[item])))
        truth.append(actual)
    group["groups"] += 1
    group["watches"] += len(totals)
    group["episodes"] += episodes
    group["changes"] += sum(map(len, moves))
    for case, (lost, down) in CASES.items():
        for mode, row in group["scenarios"][case].items():
            days = (7, 14, 21) if mode.startswith("weekly") else range(1, 22)
            if mode in ("item", "snapshot", "weekly_snapshot"):
                count = snapshot(row, totals, caps, truth, down, days, mode == "item")
            elif mode in ("fall", "fall_weekly"):
                count = falls(row, totals, truth, lost, down, mode == "fall_weekly")
            else:
                count = changes(
                    row, moves, caps, truth, lost, down, days, mode == "pulse"
                )
            row["missed"] += episodes - count


def enroll(products, start, end):
    """Join within one panel only. Never merge two enrollment dates for a seller."""
    cohorts = defaultdict(list)
    for _, days in products:
        vendors = defaultdict(dict)
        for day, (_, offers, _) in days.items():
            if start <= day <= end:
                for seller, item in offers.items():
                    if not isinstance(item, str):
                        vendors[seller][day] = item
        for seller, vendor in vendors.items():
            pairs = wake.field.timeline(vendor)
            if pairs:
                cohorts[seller, min(vendor)].append(pairs)
    return list(cohorts.values())


def panel(rows, run):
    start, end = map(daily.day_number, raw.WINDOWS[int(run)])
    buckets = {size: empty() for size in SIZES}
    for tracks in enroll(daily.products(rows), start, end):
        size = next(k for k, v in SIZES.items() if fits(len(tracks), v))
        record(buckets[size], tracks)
    return {"buckets": buckets, "total": combined(buckets.values())}


def report():
    need(raw.digest(PLAN) == PLAN_SHA)
    original = wake.read()
    with gzip.open(raw.CACHE, "rb") as f:
        need(hashlib.file_digest(f, "sha256").hexdigest() == original["daily_sha256"])
    runs = {}
    with gzip.open(raw.CACHE, "rb") as f:
        lines = (s.rstrip(b"\n").split(b"\t") for s in f)
        for k, rows in groupby(lines, key=lambda r: r[0]):
            if k == b"#":
                continue
            run = k.decode()
            need(run in ("1", "2") and run not in runs)
            runs[run] = panel(rows, run)
    doc = {
        "plan_sha256": PLAN_SHA,
        "wake_sha256": wake.PIN,
        "daily_sha256": original["daily_sha256"],
        "credit": raw.CREDIT,
        "scope": "One hypothetical host per seller and UTC enrollment date. Delivery and outages simulated. No rows, seller IDs or personal data exported.",
        "runs": runs,
    }
    check(doc)
    return doc


def validate(group):
    need(set(group) == {*BASE, "scenarios"})
    need(all(type(group[k]) is int and group[k] >= 0 for k in BASE))
    w, g, n = group["watches"], group["groups"], group["episodes"]
    need(g <= w and n <= group["changes"] <= 21 * w)
    frames = group["scenarios"]
    need(set(frames) == set(CASES))
    for case, (lost, down) in CASES.items():
        modes = frames[case]
        need(set(modes) == set(MODES))
        for mode, row in modes.items():
            need(set(row) == set(COUNTS))
            need(all(type(v) is int and v >= 0 for v in row.values()))
            need(row["attempts"] == row["get"] + row["push"])
            need(row["push_empty"] <= row["push"] and row["push_failed"] <= row["push"])
            need(row["get_failed"] <= row["get"] and row["gap_get"] <= row["get"])
            need(
                row["received"]
                == row["attempts"] - row["get_failed"] - row["push_failed"]
            )
            need(row["empty"] <= row["received"] <= row["empty"] + row["rows"])
            need(row["first"] + row["delayed"] + row["missed"] == n)
            need(row["delayed"] <= row["lag_days"] <= row["delayed"] * 20)
            need(n - row["missed"] <= row["checks"] <= row["rows"] <= 21 * w)
            need(row["push"] == frames["perfect"][mode]["push"])
            if not lost:
                need(row["push_failed"] == 0)
            if not down:
                need(row["get_failed"] == 0)
            if mode != "pulse":
                need(row["push_empty"] == row["gap_get"] == 0)
            if mode not in ("pulse", "fall", "fall_weekly"):
                need(row["push"] == 0)
                need(
                    row["get"]
                    == (w if mode == "item" else g)
                    * (3 if mode.startswith("weekly") else 21)
                )
                if not down:
                    need(row == frames["perfect"][mode])
            if mode in ("item", "snapshot", "weekly_snapshot"):
                checks = w * (
                    3 - int(bool(down)) if mode == "weekly_snapshot" else 21 - len(down)
                )
                need(row["rows"] == row["checks"] == checks)
            elif mode in ("delta", "weekly_delta", "pulse"):
                need(row["rows"] == group["changes"])
            else:
                need(row["rows"] == row["received"] == row["checks"])
        pulse = modes["pulse"]
        need(pulse["push"] == 21 * g and pulse["push_failed"] == len(lost) * g)
        need(pulse["gap_get"] == int(bool(down)) * g)
        need(pulse["get"] == pulse["push_failed"] + pulse["gap_get"])
        need(pulse["get_failed"] == len(down) * g)
        need(pulse["received"] == (21 - len(down)) * g + pulse["gap_get"])
        need(modes["fall"]["get"] == 0)
        need(modes["fall"]["push"] == modes["fall_weekly"]["push"])
        for key in ("first", "delayed", "missed", "lag_days", "checks"):
            need(modes["item"][key] == modes["snapshot"][key])
            need(modes["delta"][key] == pulse[key])
        if not down:
            need(modes["delta"]["checks"] == group["changes"])
            need(modes["snapshot"]["first"] == pulse["first"] == n)
        need(modes["weekly_delta"]["missed"] <= modes["weekly_snapshot"]["missed"])
        need(modes["delta"]["missed"] <= modes["snapshot"]["missed"])


def check(doc):
    source = wake.read()
    need(doc["plan_sha256"] == raw.digest(PLAN) == PLAN_SHA)
    need(doc["wake_sha256"] == wake.PIN and doc["credit"] == raw.CREDIT)
    need(doc["daily_sha256"] == source["daily_sha256"])
    need(set(doc["runs"]) == {"1", "2"})
    for run, panel_data in doc["runs"].items():
        ref = source["runs"][run]
        total = panel_data["total"]
        sizes = panel_data["buckets"]
        need(set(sizes) == set(SIZES))
        for size, group in sizes.items():
            validate(group)
            lo, hi = SIZES[size]
            need(
                lo * group["groups"]
                <= group["watches"]
                <= (hi or total["watches"]) * group["groups"]
            )
        validate(total)
        need(total == combined(sizes.values()))
        need(
            total["watches"] == ref["registrations"]
            and total["episodes"] == ref["episodes"]
        )
        need(total["changes"] == ref["scenarios"]["perfect"]["change"]["signals"])
        for case, previous in (("perfect", "perfect"), ("push_8_14", "lost_8_14")):
            frames = total["scenarios"][case]
            controls = ref["scenarios"][previous]
            for mode, control in (
                ("item", "daily"),
                ("weekly_delta", "weekly"),
                ("fall", "fall"),
                ("fall_weekly", "fall_weekly"),
            ):
                row = frames[mode]
                expected = controls[control]
                need(
                    all(
                        row[k] == expected[k]
                        for k in ("first", "delayed", "missed", "lag_days")
                    )
                )
                need(
                    row["push"] == expected["signals"]
                    and row["push_failed"] == expected["lost"]
                )
                if mode != "weekly_delta":
                    need(row["checks"] == expected["visits"])


def read():
    body = OUT.read_bytes()
    need(hashlib.sha256(body).hexdigest() == PIN)
    data = json.loads(body)
    need(body == daily.canonical(data))
    check(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        need(saved == report())
    for k, panel_data in saved["runs"].items():
        stats = panel_data["total"]
        print(
            k,
            stats["groups"],
            stats["watches"],
            stats["scenarios"]["push_8_14"]["pulse"],
        )
