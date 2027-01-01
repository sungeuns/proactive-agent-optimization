"""Offline, paired October price snapshots. No Shopify data or customer records."""

import argparse
import base64
import csv
import hashlib
import json
import random
import struct
import zlib
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import require, unique

from .directory_history import ROOT, SOURCES
from .directory_transfer import PIN

OUT = ROOT / "results/twin-history.json"
DAYS = 21
WINDOWS = ((10, 31), (10, 17), (17, 24), (24, 31))
SEED = 2810
MODES = ("round", "down", "high", "start_high", "lower", "late_down")
PERIODS = (1, 2, 3, 7)


def encode(line):
    """Save 3 daily comparisons and whether the first rebound exactly matched initial."""
    require(1 < len(line) <= DAYS + 1 and min(line) > 0)
    base = peak = prior = line[0]
    down = lower = high = 0
    exact = resolved = False
    for i, value in enumerate(line[1:]):
        if value < prior:
            down |= 1 << i
        if value < base:
            lower |= 1 << i
        elif lower and not resolved:
            exact = value == base
            resolved = True
        if value < peak:
            high |= 1 << i
        prior = value
        peak = max(peak, value)
    return down | lower << DAYS | high << (2 * DAYS) | int(exact) << 63


def read(path, month):
    """A single pass over the original CSV. No filling across missing dates."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require(digest == PIN[month])
    inventory = {}
    volume, sizes = Counter(), Counter()
    previous = set()
    current = set()
    pairs = Counter()
    prior = 0
    lines = iter(raw.splitlines(keepends=True))
    require(
        next(lines).decode("utf-8-sig").strip() == "date,premise_code,item_code,price"
    )
    for row in lines:
        stamp, store, item, amount = next(csv.reader([row.decode()]))
        day = int(stamp[-2:])
        require(stamp == f"{month}-{day:02d}" and prior <= day <= 31)
        volume[day] += 1
        sizes[day] += len(row)
        if day < 10:
            prior = day
            continue
        if day != prior:
            previous, current = current, set()
            prior = day
        key = store, item
        require(key not in current)
        current.add(key)
        value = Decimal(amount) * 100
        require(value == int(value) > 0)
        if day in (10, 17, 24) and key not in inventory:
            inventory[key] = [0] * (DAYS + 1)
        if key in previous:
            pairs[day] += 1
        if key in inventory:
            inventory[key][day - 10] = int(value)
    require(set(range(10, 32)) <= volume.keys())
    # Seeded order ignores both prices and subsequent success. No individual IDs retained.
    scenarios = {}
    for left, right in WINDOWS:
        rank = sorted(k for k, v in inventory.items() if v[left - 10])
        require(len(rank) == volume[left])
        random.Random(SEED).shuffle(rank)
        packed = bytearray()
        for key in rank:
            values = inventory[key][left - 10 : right - 9]
            if all(values):
                packed.extend(struct.pack("<Q", encode(values)))
        scenarios[f"{left}-{right}"] = {
            "complete": len(packed) // 8,
            "indicators": base64.b64encode(zlib.compress(packed, 9)).decode(),
        }
    return {
        "sha256": digest,
        "rows": sum(volume.values()),
        "bytes": len(raw),
        "daily_rows": [volume[k] for k in range(10, 32)],
        "daily_row_bytes": [sizes[k] for k in range(10, 32)],
        "adjacent_matches": [pairs[k] for k in range(11, 32)],
        "windows": scenarios,
    }


def unpack(panel, horizon):
    size = panel["complete"]
    require(type(size) is int and 0 <= size < 50000)
    raw = zlib.decompress(base64.b64decode(panel["indicators"], validate=True))
    require(len(raw) == size * 8)
    return [decode(v, horizon) for (v,) in struct.iter_unpack("<Q", raw)]


class Profile(NamedTuple):
    down: int
    lower: int
    high: int
    start_high: int
    start: int
    end: int
    exact: int


def decode(v, horizon=DAYS):
    mask = (1 << horizon) - 1
    down, lower, high = (v >> bit & mask for bit in (0, DAYS, 2 * DAYS))
    start_high = high & ~(high << 1)
    exact = v >> 63
    start = (lower & -lower).bit_length() - 1 if lower else horizon
    after = ~lower & mask & (-1 << start)
    end = (after & -after).bit_length() - 1 if after else horizon
    require(not (lower & ~high or down & ~high or start_high & ~down))
    require(start == horizon or (down >> start) & 1)
    require(not exact or end < horizon)
    return Profile(down, lower, high, start_high, start, end, exact)


def capture(folder):
    return {month: read(folder / f"pricecatcher_{month}.csv", month) for month in PIN}


# Hash comparison indicators before compression, independent of the local zlib version.
INPUTS = "899632a268e31edc86d3eab0e7772a691b48cfc09d7f7c31e8ad4dd22f875338"


def identity(raw):
    clean = {}
    for month, panel in raw.items():
        windows = {}
        for key, w in panel["windows"].items():
            data = zlib.decompress(base64.b64decode(w["indicators"], validate=True))
            windows[key] = w | {"indicators": hashlib.sha256(data).hexdigest()}
        clean[month] = panel | {"windows": windows}
    return hashlib.sha256(
        json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def score(rows, horizon, checked, gets):
    counts = Counter()
    one_day = late = exact = closed = 0
    for p, first in zip(rows, checked, strict=True):
        if p.end == horizon:
            continue
        closed += 1
        if first < p.end:
            require(first >= p.start)
            counts[first - p.start] += 1
            exact += p.exact
        else:
            one_day += p.end - p.start == 1
            late += first < horizon
    hits = sum(counts.values())
    return {
        "gets": gets,
        "in_window": hits,
        "same_day": counts[0],
        "missed": closed - hits,
        "delay_days": sum(k * v for k, v in counts.items()),
        "one_day_missed": one_day,
        "late_other_window": late,
        "exact_hit": exact,
    }


def periodic(rows, horizon, period, phase):
    """All open watches are checked on the same calendar days."""
    days = [i for i in range(horizon) if (i + 1) % period == phase]
    checked = [horizon] * len(rows)
    gets = 0
    for j, r in enumerate(rows):
        for i in days:
            gets += 1
            if r.lower >> i & 1:
                checked[j] = i
                break
    return score(rows, horizon, checked, gets)


def trial(rows, horizon, mode, cap=None):
    """While unresolved, prioritize today's hint, then least recently read.

    When capped, fill remaining slots by rotation. A failed or late check uses
    the same budget as a hit. Only observed prices can stop a watch.
    """
    require(mode in MODES)
    marks = {
        "round": lambda r: 0,
        "down": lambda r: r.down,
        "high": lambda r: r.high,
        "start_high": lambda r: r.start_high,
        "lower": lambda r: r.lower,
        "late_down": lambda r: r.down << 1,
    }
    flags = list(map(marks[mode], rows))
    checked = [horizon] * len(rows)
    queue = list(range(len(rows)))
    gets = peak = 0
    for day in range(horizon):
        bit = 1 << day
        if cap is None:
            picks = [i for i in queue if flags[i] & bit]
        else:
            first = []
            other = []
            for i in queue:
                (first if flags[i] & bit else other).append(i)
            picks = (first + other)[:cap]
        gets += len(picks)
        peak = max(peak, len(picks))
        selected = set(picks)
        remaining = [i for i in queue if i not in selected]
        for i in picks:
            if rows[i].lower & bit:
                checked[i] = day
            else:
                remaining.append(i)
        queue = remaining
    return score(rows, horizon, checked, gets) | {"peak": peak}


def confusion(rows, mode):
    positive = false = miss = new = 0
    for r in rows:
        flags = getattr(r, mode)
        positive += (flags & r.lower).bit_count()
        false += (flags & ~r.lower).bit_count()
        miss += (r.lower & ~flags).bit_count()
        if flags >> r.start & 1:
            new += 1
    return {
        "both": positive,
        "hint_only": false,
        "lower_only": miss,
        "at_first_drop": new,
    }


def snapshot(series):
    return {"once": sum(series), "pairwise": 2 * sum(series) - series[0] - series[-1]}


def analyze(panel, left, right):
    horizon = right - left
    rows = unpack(panel["windows"][f"{left}-{right}"], horizon)
    daily = panel["daily_rows"][left - 10 : right - 9]
    counts = Counter(r.end - r.start for r in rows if r.end < horizon)
    total = sum(counts.values())
    data = {
        "initial": daily[0],
        "complete": len(rows),
        "closed": total,
        "exact": sum(r.exact for r in rows),
        "no_lower": sum(r.start == horizon for r in rows),
        "unresolved": sum(r.start < horizon == r.end for r in rows),
        "duration": {str(k): v for k, v in sorted(counts.items())},
        "rows": snapshot(daily),
        "row_bytes": snapshot(panel["daily_row_bytes"][left - 10 : right - 9]),
        "joined": sum(panel["adjacent_matches"][left - 10 : right - 10]),
    }
    if not total:
        return data
    data["conditions"] = {
        m: confusion(rows, m) for m in ("down", "lower", "high", "start_high")
    }
    data["calendar"] = {
        str(p): [periodic(rows, horizon, p, k) for k in range(p)] for p in PERIODS
    }
    data["only"] = {m: trial(rows, horizon, m) for m in MODES if m != "round"}
    starts = Counter(r.start for r in rows if r.end < horizon)
    data["budgets"] = {
        str(n): {
            "per_day": len(rows) // n,
            "same_day_oracle": sum(min(k, len(rows) // n) for k in starts.values()),
            "runs": {m: trial(rows, horizon, m, len(rows) // n) for m in MODES},
        }
        for n in (10, 100)
    }
    if horizon == DAYS:
        # Vary only the unresolved tie order. No additional observations or subjects.
        data["rotation_sensitivity"] = []
        for seed in range(SEED + 1, SEED + 6):
            alternate = list(rows)
            random.Random(seed).shuffle(alternate)
            data["rotation_sensitivity"].append(
                {
                    str(n): {
                        m: trial(alternate, horizon, m, len(rows) // n)
                        for m in ("round", "down", "lower")
                    }
                    for n in (10, 100)
                }
            )
    require(
        total
        == data["calendar"]["1"][0]["same_day"]
        == data["only"]["down"]["same_day"]
        == data["only"]["lower"]["same_day"]
    )
    require(data["no_lower"] + data["unresolved"] + total == len(rows))
    for key, phases in data["calendar"].items():
        require(sum(r["same_day"] for r in phases) == total)
        require(
            sum(r["in_window"] for r in phases)
            == sum(min(int(key), duration) * v for duration, v in counts.items())
        )
    return data


def calculate(raw):
    require(identity(raw) == INPUTS and set(raw) == set(PIN))
    return {
        month: {f"{a}-{b}": analyze(v, a, b) for a, b in WINDOWS}
        for month, v in raw.items()
    }


def report():
    r = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(set(r) == {"source", "license", "panels", "metrics"})
    require(
        r["source"] == "https://data.gov.my/data-catalogue/pricecatcher"
        and r["license"] == "CC BY 4.0"
    )
    require(
        json.dumps(calculate(r["panels"]), sort_keys=True)
        == json.dumps(r["metrics"], sort_keys=True)
    )
    return r


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    arguments = cli.add_mutually_exclusive_group()
    arguments.add_argument("--measure", action="store_true")
    arguments.add_argument("--replay", action="store_true")
    cli.add_argument("--folder", type=Path, default=SOURCES)
    args = cli.parse_args()
    if args.measure or args.replay:
        data = capture(args.folder)
        if args.measure:
            result = {
                "source": "https://data.gov.my/data-catalogue/pricecatcher",
                "license": "CC BY 4.0",
                "panels": data,
                "metrics": calculate(data),
            }
            OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        else:
            require(identity(data) == INPUTS)
    for month, windows in report()["metrics"].items():
        for period, r in windows.items():
            print(month, period, r["complete"], "complete,", r["closed"], "closed")


if __name__ == "__main__":
    main()
