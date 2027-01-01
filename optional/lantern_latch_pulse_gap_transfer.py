"""Run weekly public summaries and private SQLite reviews on daily French quotes."""

import argparse
import gzip
import hashlib
import json
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap as g
from tools.lantern_latch_pulse_pace_hint import _put, _take
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_cost as cost
from . import lantern_latch_pulse_gap_field as field

base, source = field.base, field.source
STEM = field.STEM + "-transfer"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "944a5731053f85b5863af13b809b8ca5c22d63cd3172f425424f9680ddae8aca"
PIN = "2d0eee981c7236c1a7bb508dab4c116704ac67c041784598c504a9155144ba0c"
CREDIT = field.CREDIT | {
    "changes": "Sampled published French diesel quotes at daily midnight. Mapped euro cents per ten litres to synthetic integer KRW with dummy availability and zero shipping. Offline review only."
}
FIELDS = (
    "stations",
    "catalogs",
    "weeks",
    "acks",
    "visits",
    "stale",
    "stale_anchor",
    "episodes",
    "reachable",
    "unreachable",
    "direct",
    "reentries",
    "same_true",
    "daily_episodes",
    "found",
    "recovered",
    "same_recovered",
    "missed_intraday",
    "stale_anchor_found",
    "stale_found",
    "wrong",
    "duplicates",
    "csv",
    "json",
    "changes",
    "csv_raw",
    "json_raw",
    "changes_raw",
)


def changes(first, at, columns):
    """Restore each trusted ordered daily history from the opening price."""
    out = bytearray(b"D")
    head = (first, first + 7, len(columns), at, at + 7 * source.DAY)
    for v in head:
        _put(out, v)
    for col in columns:
        require(len(col) == 8)
        edits = [(i, b - a) for i, (a, b) in enumerate(pairwise(col), 1) if b != a]
        _put(out, len(edits))
        last = 0
        for i, delta in edits:
            _put(out, i - last)
            _put(out, cost.signed(delta))
            last = i
    pos = 1
    for v in head:
        n, pos = _take(out, pos)
        require(v == n)
    for col in columns:
        values = [col[0]]
        n, pos = _take(out, pos)
        for _ in range(n):
            dist, pos = _take(out, pos)
            delta, pos = _take(out, pos)
            require(dist and delta)
            values.extend([values[-1]] * (dist - 1))
            values.append(values[-1] + cost.unpack(delta))
        values.extend([values[-1]] * (8 - len(values)))
        require(tuple(values) == tuple(col))
    require(pos == len(out))
    return bytes(out)


def daily(times, prices):
    clock = range(base.START, base.END + 1, source.DAY)
    positions = [bisect_right(times, t) - 1 for t in clock]
    require(positions[0] >= 0)
    totals = [prices[i] for i in positions]
    stale = [t - times[i] > source.WEEK for t, i in zip(clock, positions, strict=True)]
    return prices[0] - 20, totals, stale, positions, prices


def exports(keys, stations, start):
    rows = []
    for i, values in enumerate(zip(*(s[1] for s in stations), strict=True)):
        stamp = (start + timedelta(days=i)).isoformat()
        lines = ["id,price,shipping,availability,observed_at"]
        lines.extend(
            f"{key},{value} KRW,KR:::0 KRW,in_stock,{stamp}"
            for key, value in zip(keys, values, strict=True)
        )
        rows.append(("\n".join(lines) + "\n").encode())
    return rows


def evaluate(stats, station, day):
    cap, totals, stale, positions, prices = station
    col = totals[day : day + 8]
    p, t = positions[day], positions[day + 7]
    entries = sum(prices[i - 1] > cap >= prices[i] for i in range(p + 1, t + 1))
    daily_entries = sum(a > cap >= b for a, b in pairwise(col))
    reachable = bool(entries and col[-1] <= cap)
    found = bool(daily_entries and col[-1] <= cap)
    direct = col[0] > cap >= col[-1]
    reentry = reachable and not direct
    same = col[0] == col[-1]
    require(direct <= found <= reachable and daily_entries <= entries)
    stats["visits"] += 1
    stats["stale_anchor"] += stale[day]
    stats["stale"] += stale[day + 7]
    stats["episodes"] += entries
    stats["daily_episodes"] += daily_entries
    stats["reachable"] += reachable
    stats["unreachable"] += entries - reachable
    stats["direct"] += direct
    stats["reentries"] += reentry
    stats["same_true"] += reentry and same
    stats["found"] += found
    stats["recovered"] += reentry and found
    stats["same_recovered"] += reentry and same and found
    stats["missed_intraday"] += reachable and not found
    stats["stale_anchor_found"] += stale[day] and found
    stats["stale_found"] += stale[day + 7] and found
    return found


def batch(stats, stations, start):
    require(1 <= len(stations) <= 100)
    stats["stations"] += len(stations)
    stats["catalogs"] += 1
    series = f"Test{start.year}_{stats['catalogs']:02}"
    keys = [f"K{i:03}" for i in range(len(stations))]
    caps = {k: s[0] for k, s in zip(keys, stations, strict=True)}
    sheets = exports(keys, stations, start)
    require(len(sheets) == 169)
    with TemporaryDirectory() as folder:
        path = Path(folder).resolve() / "agent.db"
        setup = g.enroll(path, series, 1, caps, sheets[0])
        require(setup["status"] == "enrolled" and not setup["pending"])
        for day in range(0, 168, 7):
            first = day + 1
            end = first + 7
            chunk = sheets[day : day + 8]
            raw = g.build(series, first, iter(chunk))
            merged = g.merge(
                [
                    g.build(series, first, chunk[:4]),
                    g.build(series, first + 3, chunk[3:]),
                ]
            )
            require(merged == raw)
            reply = g.review(path, end, merged)
            require(reply["status"] == "updated" and reply["through"] == end)
            require(not reply["may_display"] and not reply["sent"])
            expected = {
                key: {"total": station[1][day + 7], "seen_at": end}
                for key, station in zip(keys, stations, strict=True)
                if evaluate(stats, station, day)
            }
            stats["weeks"] += 1
            stats["wrong"] += int(
                reply["pending"] != expected or reply["new"] != sorted(expected)
            )
            require(not stats["wrong"])
            if expected:
                ack = g.ack(path, end, reply["receipt"])
                require(ack["status"] == "acknowledged" and not ack["pending"])
                stats["acks"] += 1
            else:
                require(reply["receipt"] is None)
            saved = g.status(path)
            require(saved["through"] == end and not saved["pending"])
            replay = g.review(path, end, merged)
            require(replay["status"] == "duplicate")
            stats["duplicates"] += len(replay["new"]) + len(replay["pending"])
            require(not stats["duplicates"])
            binary = changes(
                first,
                int(start.timestamp()) + day * source.DAY,
                [s[1][day : day + 8] for s in stations],
            )
            for kind, payload in (
                ("csv", b"".join(chunk[1:])),
                ("json", merged),
                ("changes", binary),
            ):
                stats[kind + "_raw"] += len(payload)
                stats[kind] += min(
                    len(payload), len(gzip.compress(payload, 6, mtime=0))
                )


def panel(year):
    start = datetime(int(year), 4, 14, tzinfo=timezone(timedelta(hours=2)))
    support = dict.fromkeys(field.SUPPORT, 0)
    stats = dict.fromkeys(FIELDS, 0)
    group = []
    for times, prices in field.histories(year, field.PANELS[year], support):
        group.append(daily(times, prices))
        if len(group) == 100:
            batch(stats, group, start)
            group = []
    if group:
        batch(stats, group, start)
    return stats


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as workers:
        panels = dict(zip(field.PANELS, workers.map(panel, field.PANELS), strict=True))
    return check(
        {"plan": PLAN_SHA, "credit": CREDIT, "reference": field.PIN, "panels": panels}
    )


def totals(doc, keys=tuple(field.PANELS)):
    return {key: sum(doc["panels"][y][key] for y in keys) for key in FIELDS}


def check(doc):
    require(doc.keys() == {"plan", "credit", "reference", "panels"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(doc["credit"] == CREDIT and doc["reference"] == field.PIN)
    reference = field.read()
    require(doc["panels"].keys() == field.PANELS.keys())
    for y, row in doc["panels"].items():
        base.counts(row, FIELDS)
        ref = field.totals(reference, keys=(y,))
        for key in (
            "visits",
            "episodes",
            "reachable",
            "unreachable",
            "reentries",
            "same_true",
            "stale",
        ):
            require(row[key] == ref[key])
        require(row["stations"] * 24 == row["visits"])
        require(
            row["catalogs"] == (row["stations"] + 99) // 100
            and row["weeks"] == 24 * row["catalogs"]
        )
        require(row["direct"] == ref["arms"]["latest"]["found"])
        require(
            row["direct"] + row["recovered"]
            == row["found"]
            == row["reachable"] - row["missed_intraday"]
        )
        require(row["same_recovered"] <= min(row["same_true"], row["recovered"]))
        require(
            row["acks"] <= min(row["weeks"], row["found"])
            and row["found"] <= row["daily_episodes"] <= row["episodes"]
        )
        require(
            row["stale_anchor_found"] <= min(row["stale_anchor"], row["found"])
            and row["stale_found"] == 0
        )
        require(row["duplicates"] == row["wrong"] == 0)
        for kind in ("csv", "json", "changes"):
            require(0 < row[kind] <= row[kind + "_raw"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    stored = read()
    if parser.parse_args().replay:
        require(measure() == stored)
    print(totals(stored))
