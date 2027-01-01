"""Measure local-minute Flycart storage and actual WordPress selection clocks."""

import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quotepulse_plugin as plug

HERE = Path(__file__).resolve()
PHP = HERE.with_suffix(".php")
WORK = plug.ROOT / "artifacts/ow-rulefeed-clock"
DATA = plug.OUT.with_name("catch-renew-rulefeed-clock.json")
ZONES = {
    "UTC": "UTC",
    "Asia/Seoul": "Asia/Seoul",
    "Asia/Kolkata": "Asia/Kolkata",
    "Asia/Kathmandu": "Asia/Kathmandu",
    "+05:45": 20700,
    "-03:30": -12600,
    "America/New_York": "America/New_York",
    "Australia/Lord_Howe": "Australia/Lord_Howe",
}
BASE = {
    "january": ("2026-01-11 09:00", "2026-01-11 09:15"),
    "july": ("2026-07-11 09:00", "2026-07-11 09:15"),
    "same": ("2026-12-11 09:00", "2026-12-11 09:00"),
    "year": ("2026-01-11 09:00", "2026-12-11 09:00"),
}
DST = {
    "America/New_York": {
        "gap": ("2026-03-08 02:10", "2026-03-08 02:15"),
        "fold": ("2026-11-01 01:10", "2026-11-01 01:15"),
        "spring": ("2026-03-08 01:45", "2026-03-08 03:15"),
        "fall": ("2026-11-01 00:45", "2026-11-01 02:15"),
    },
    "Australia/Lord_Howe": {
        "gap": ("2026-10-04 02:10", "2026-10-04 02:15"),
        "fold": ("2026-04-05 01:40", "2026-04-05 01:45"),
        "spring": ("2026-10-04 01:45", "2026-10-04 02:45"),
        "fall": ("2026-04-05 01:15", "2026-04-05 02:15"),
    },
}


def labels(zone):
    return BASE | DST.get(zone, {})


def inputs():
    return {
        zone: [[name, *pair] for name, pair in labels(zone).items()] for zone in ZONES
    }


def capture():
    WORK.mkdir(exist_ok=True)
    report = {
        "inputs": inputs(),
        "zip": plug.ZIP,
        "php": hashlib.sha256(PHP.read_bytes()).hexdigest(),
        "zones": {},
    }
    with patch.object(plug, "FIXTURE", PHP), plug.shop() as run:
        for key, setting in ZONES.items():
            print(key, file=sys.stderr, flush=True)
            report["zones"][key] = run("cases", [setting, list(labels(key).values())])
        target = (int(time.time()) // 60 + 1) * 60
        if time.time() > target - 9:
            target += 60
        print("Minute", target, file=sys.stderr, flush=True)
        time.sleep(max(0, target - 7 - time.time()))
        report["boundary"] = run("probes", [target, list(ZONES.values())])
    return report


def save_capture():
    result = capture()
    print(json.dumps(inspect(result), sort_keys=True))
    path = WORK / f"trial-{result['boundary']['target']}.json"
    with path.open("x") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print(path.relative_to(plug.ROOT))


def require(ok):
    if not ok:
        raise ValueError("Clock observation mismatch")


def label_time(text):
    return int(
        datetime.strptime(text, "%Y-%m-%d %H:%M")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )


LOW = label_time("2025-12-15 00:00")
HIGH = label_time("2027-01-15 00:00")


def slices(stored, segments):
    """Inverse of utc + active offset. Return disjoint constant-offset UTC pieces."""
    start, end = stored
    require(
        type(start) is int
        and type(end) is int
        and LOW + 86400 <= start <= end < HIGH - 86400
    )
    require(segments and segments[0][0] == LOW)
    pieces = []
    for (a, offset), b in zip(
        segments, [row[0] for row in segments[1:]] + [HIGH], strict=True
    ):
        require(
            type(offset) is int
            and abs(offset) <= 14 * 3600
            and type(a) is int
            and a < b
        )
        lo = max(a, start - offset)
        hi = min(b, end - offset + 1)
        if lo < hi:
            pieces.append((lo, hi, offset))
    return pieces


def stable(stored, segments):
    """Reject skipped/repeated labels, internal jumps and clipped endpoints."""
    pieces = slices(stored, segments)
    if len(pieces) != 1:
        return None
    start, stop, offset = pieces[0]
    if (start + offset, stop + offset - 1) != tuple(stored):
        return None
    return start, stop


def inspect(data):
    require(
        data["zip"] == plug.ZIP
        and data["php"] == hashlib.sha256(PHP.read_bytes()).hexdigest()
    )
    require(data["inputs"] == inputs())
    raw = data["boundary"]
    t = raw["target"]
    require(type(t) is int and t % 60 == 0 and t > 0)
    require(
        data["zones"].keys()
        == ZONES.keys()
        == raw["storage"].keys()
        == raw["samples"].keys()
    )
    total = {
        "minutes": 0,
        "stable": 0,
        "current_offset_wrong": 0,
        "whole_hours_wrong": 0,
        "as_utc_wrong": 0,
        "real_queries": 0,
        "cached_wrong": 0,
        "normalized": 0,
    }
    for zone, d in data["zones"].items():
        require(
            d["zone"] == zone and d["versions"] == ["7.2", "11.4.1", "2.6.18", "8.5.4"]
        )
        segments = d["segments"]
        current = int(float(raw["samples"][zone][0]["option"]) * 3600)
        if LOW <= t < HIGH:
            require(current == next(s for a, s in reversed(segments) if a <= t))
        for name, r in zip(labels(zone), d["rows"], strict=True):
            source = labels(zone)[name]
            stored = list(map(label_time, source))
            require(r["stored"] == stored)
            intervals = slices(stored, segments)
            total["minutes"] += 1
            for (utc, normalized), label in zip(r["native"], source, strict=True):
                offset = next(s for a, s in reversed(segments) if a <= utc)
                require(utc + offset == label_time(normalized))
                total["normalized"] += normalized != label
            if name == "gap":
                require(not intervals)
            elif name == "fold":
                require(len(intervals) == 2)
            if z := stable(stored, segments):
                total["stable"] += 1
                require(z == (r["native"][0][0], r["native"][1][0] + 1))
                for key, assumed in (
                    ("current_offset_wrong", current),
                    ("whole_hours_wrong", int(current / 3600) * 3600),
                    ("as_utc_wrong", 0),
                ):
                    total[key] += z != (stored[0] - assumed, stored[1] - assumed + 1)
        wall = t + current
        require(
            raw["storage"][zone] == [[wall - 60, wall], [wall, wall + 60], [wall, wall]]
        )
        for delta, sample in zip((-1, 0, 1), raw["samples"][zone], strict=True):
            [[micro, a, b]] = sample["sql"]
            require(sample["start"] <= micro <= sample["finish"])
            require(
                sample["start"] // 1000000 == sample["finish"] // 1000000 == t + delta
            )
            require(a == b == sample["clock"] == t + delta + current)
            require(float(sample["option"]) * 3600 == current)
            require(sample["fresh"] == [delta <= 0, delta >= 0, delta == 0])
            total["real_queries"] += 1
            if sample["cached"] is not None:
                require(
                    sample["cached"] == [True, delta == 1, delta == 1]
                    and sample["cached"] != sample["fresh"]
                )
                total["cached_wrong"] += 1
    require(
        total["cached_wrong"] == 2 and total["stable"] == 30 and total["minutes"] == 40
    )
    return total


PIN = "773d824cc7bae671fdc374dc1f790eae6d9a0de8e7f4f879fb70aaa42492bc7b"


def frozen():
    raw = DATA.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        save_capture()
    elif len(sys.argv) == 1:
        print(json.dumps(inspect(frozen()), sort_keys=True))
    else:
        raise SystemExit(
            "usage: python3 -B -S -m optional.catch_renew_rulefeed_clock [--live]"
        )
