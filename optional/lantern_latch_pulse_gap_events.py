"""Measure event ingestion and actual weekly review against French diesel history."""

import argparse
import gzip
import hashlib
import json
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import groupby, pairwise
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap as g
from tools import lantern_latch_pulse_gap_events as issuer
from tools.lantern_latch_pulse_pace_hint import _put, _take
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_hint as h
from . import lantern_latch_pulse_gap_transfer as transfer

field, source, cost = h.field, h.source, transfer.cost
base, WEEK = field.base, source.WEEK
STEM = field.STEM + "-events"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "cd1fbef21912959b1986e2906acc5b9a7bceb1ad732201016fd5d9c67eebbf25"
PIN = "182ee7a1f77cccf104959aedacb27c8e6e6751f07821c6fca0c11e26dad2622e"
CREDIT = h.CREDIT | {
    "changes": "Weekly offline reviews of changed French diesel quotes. Euro cents per ten litres mapped to synthetic integer KRW. Simulated caps, shipping and stock. No actual alerts or promotions."
}
COSTS = ("daily_csv", "full_csv", "event_csv", "changes", "json", "daily_json")
FIELDS = (
    "stations",
    "catalogs",
    "weeks",
    "visits",
    "episodes",
    "reachable",
    "unreachable",
    "direct",
    "daily",
    "found",
    "missed_intraday",
    "same_true",
    "same_recovered",
    "paired",
    "regular",
    "regular_ticks",
    "edits",
    "ticks",
    "daily_rows",
    "full_rows",
    "event_rows",
    "acks",
    "daily_acks",
    "wrong",
    "duplicates",
    *COSTS,
    *(k + "_raw" for k in COSTS),
)
HEADER = "row,observed_at,id,before_total,after_total\n"
FULL = "id,price,shipping,availability,observed_at\n"


def week(times, prices, start):
    """Offset 0 is the cached price. The right boundary is included once."""
    left = bisect_right(times, start) - 1
    right = bisect_right(times, start + WEEK)
    require(left >= 0)
    return [(0, prices[left])] + [
        (times[i] - start, prices[i])
        for i in range(left + 1, right)
        if prices[i] != prices[i - 1]
    ]


def score(row, path, cap, values):
    """Ground truth and two schedule controls, independent of the issuer."""
    x, y = values[0], values[-1]
    require((x, y) == (path[0][1], path[-1][1]))
    entries = sum(a > cap >= b for (_, a), (_, b) in pairwise(path))
    direct = x > cap >= y
    daily = y <= cap and max(values[:-1]) > cap
    found = y <= cap and entries > 0
    same = x == y and found
    # Counterfactual per-item budget includes the close, even in a quiet week.
    n = len(path) - int(path[-1][0] == WEEK)
    times = [t for t, _ in path]
    regular = y <= cap and any(
        path[bisect_right(times, i * WEEK // n) - 1][1] > cap for i in range(n)
    )
    require(direct <= regular <= found and direct <= daily <= found)
    row["visits"] += 1
    row["episodes"] += entries
    row["reachable"] += found
    row["unreachable"] += entries - found
    row["direct"] += direct
    row["missed_intraday"] += found and not daily
    row["same_true"] += same
    row["same_recovered"] += same and not daily
    row["paired"] += same and len(path) == 3
    row["regular"] += regular
    row["regular_ticks"] += n
    return daily, found


def exports(keys, paths, start):
    """Create the change CSV and its exact full-market snapshot equivalents."""
    edits = sorted(
        (t, i, a, b)
        for i, path in enumerate(paths)
        for (_, a), (t, b) in pairwise(path)
    )
    rows, snapshots = [HEADER], []
    totals = [p[0][1] for p in paths]

    def prefix(i):
        return f"{keys[i]},{totals[i]} KRW,KR:::0 KRW,in_stock,"

    items = [prefix(i) for i in range(len(keys))]
    for t, group in groupby(edits, key=lambda edit: edit[0]):
        stamp = (start + timedelta(seconds=t)).isoformat()
        for _, i, a, b in group:
            require(totals[i] == a and a != b)
            rows.append(f"{len(rows)},{stamp},{keys[i]},{a} KRW,{b} KRW\n")
            totals[i] = b
            items[i] = prefix(i)
        snapshots.append((FULL + (stamp + "\n").join(items) + stamp + "\n").encode())
    if not edits or edits[-1][0] < WEEK:
        stamp = (start + timedelta(seconds=WEEK)).isoformat()
        snapshots.append((FULL + (stamp + "\n").join(items) + stamp + "\n").encode())
    return len(edits), "".join(rows).encode(), snapshots


def changes(first, end, at, paths):
    """Trusted order and opening, individual time deltas and checked final totals."""
    out = bytearray(b"E")
    head = (first, end, at, at + WEEK, len(paths))
    for v in head:
        _put(out, v)
    for path in paths:
        _put(out, len(path) - 1)
        for (t, a), (u, b) in pairwise(path):
            _put(out, u - t)
            _put(out, cost.signed(b - a))
        _put(out, path[-1][1])
    pos = 1
    for v in head:
        n, pos = _take(out, pos)
        require(n == v)
    for path in paths:
        n, pos = _take(out, pos)
        decoded = [path[0]]
        for _ in range(n):
            dt, pos = _take(out, pos)
            delta, pos = _take(out, pos)
            t, price = decoded[-1]
            require(dt and delta and t + dt <= WEEK)
            decoded.append((t + dt, price + cost.unpack(delta)))
        last, pos = _take(out, pos)
        require(decoded == path and last == decoded[-1][1])
    require(pos == len(out))
    return bytes(out)


def charge(row, key, body):
    count = 8 if key in ("event_csv", "changes") else 0
    row[key + "_raw"] += len(body) + count
    row[key] += min(len(body), len(gzip.compress(body, 6, mtime=0))) + count


def review(row, db, end, blob, expected, daily=False):
    reply = g.review(db, end, blob)
    require(reply["status"] == "updated" and reply["through"] == end)
    require(not reply["may_display"] and not reply["sent"])
    row["wrong"] += int(
        reply["pending"] != expected or reply["new"] != sorted(expected)
    )
    require(row["wrong"] == 0)
    row["daily" if daily else "found"] += len(reply["new"])
    if expected:
        ack = g.ack(db, end, reply["receipt"])
        require(ack["status"] == "acknowledged" and not ack["pending"])
        row["daily_acks" if daily else "acks"] += 1
    else:
        require(reply["receipt"] is None)
    replay = g.review(db, end, blob)
    require(replay["status"] == "duplicate")
    row["duplicates"] += len(replay["pending"]) + len(replay["new"])
    require(row["duplicates"] == 0)


def batch(row, stations, start):
    size = len(stations)
    require(1 <= size <= 100)
    row["stations"] += size
    row["catalogs"] += 1
    series = f"Test{start.year}_{row['catalogs']:02}"
    keys = [f"K{i:03}" for i in range(size)]
    samples = [transfer.daily(*s) for s in stations]
    caps = {k: s[0] for k, s in zip(keys, samples, strict=True)}
    sheets = transfer.exports(keys, samples, start)
    first = 1
    with TemporaryDirectory() as folder:
        db, daily_db = (
            Path(folder).resolve() / name for name in ("event.db", "day.db")
        )
        for path in (db, daily_db):
            reply = g.enroll(path, series, first, caps, sheets[0])
            require(reply["status"] == "enrolled" and not reply["pending"])
        for day in range(0, 168, 7):
            at = start + timedelta(days=day)
            paths = [week(*s, base.START + day * source.DAY) for s in stations]
            # Model a separate publisher counter over the original notices,
            # never an inferred count of rows remaining in the delivered CSV.
            count = sum(
                prices[i - 1] != prices[i]
                for _, _, _, positions, prices in samples
                for i in range(positions[day] + 1, positions[day + 7] + 1)
            )
            written, edits, snapshots = exports(keys, paths, at)
            require(written == count)
            chunk = sheets[day : day + 8]
            require(snapshots[-1] == chunk[-1])
            end = first + len(snapshots)
            daily_blob = g.build(series, day + 1, chunk)
            event_blob = issuer.build(series, first, count, chunk[0], edits, chunk[-1])
            daily, events = {}, {}
            for k, col, sample in zip(keys, paths, samples, strict=True):
                values = sample[1][day : day + 8]
                d, e = score(row, col, caps[k], values)
                if d:
                    daily[k] = {"total": values[-1], "seen_at": day + 8}
                if e:
                    events[k] = {"total": values[-1], "seen_at": end}
            review(row, daily_db, day + 8, daily_blob, daily, daily=True)
            review(row, db, end, event_blob, events)
            row["weeks"] += 1
            row["edits"] += count
            row["ticks"] += len(snapshots)
            row["daily_rows"] += size * 7
            row["event_rows"] += size + count
            row["full_rows"] += size * len(snapshots)
            charge(row, "daily_csv", b"".join(chunk[1:]))
            charge(row, "full_csv", b"".join(snapshots))
            charge(row, "event_csv", edits + chunk[-1])
            charge(row, "changes", changes(first, end, int(at.timestamp()), paths))
            charge(row, "json", event_blob)
            charge(row, "daily_json", daily_blob)
            first = end


def panel(year):
    start = datetime(int(year), 4, 14, tzinfo=timezone(timedelta(hours=2)))
    support = dict.fromkeys(field.SUPPORT, 0)
    row = dict.fromkeys(FIELDS, 0)
    group = []
    for history in field.histories(year, h.YEARS[year], support):
        group.append(history)
        if len(group) == 100:
            batch(row, group, start)
            group = []
    if group:
        batch(row, group, start)
    require(support["selected"] == row["stations"])
    return row


def omission():
    """Same opening and closing do not certify complete ingestion."""
    start = datetime(2024, 4, 14, tzinfo=timezone(timedelta(hours=2)))
    path = [(0, 99), (10, 110), (20, 99)]
    _, _, opening = exports(["X"], [[(0, 99)]], start - timedelta(days=7))
    count, edits, sheets = exports(["X"], [path], start)
    args = ("Omit", 1, count, opening[-1])
    full = issuer.build(*args, edits, sheets[-1])
    require(full == g.build("Omit", 1, [opening[-1], *sheets]))
    try:
        issuer.build(*args, HEADER.encode(), sheets[-1])
    except ValueError:
        rejected = 1
    else:
        rejected = 0
    partial = issuer.build("Omit", 1, 0, opening[-1], HEADER.encode(), sheets[-1])
    outcome = {"count_rejects": rejected}
    with TemporaryDirectory() as folder:
        for key, end, blob in (("full", 4, full), ("omitted", 2, partial)):
            db = Path(folder).resolve() / (key + ".db")
            g.enroll(db, "Omit", 1, {"X": 100}, opening[-1])
            outcome[key] = len(g.review(db, end, blob)["new"])
    return outcome


def totals(doc, years=tuple(h.YEARS)):
    return {key: sum(doc["panels"][y][key] for y in years) for key in FIELDS}


def check(doc):
    require(set(doc) == {"plan", "credit", "hint", "transfer", "panels", "omission"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["credit"] == CREDIT
        and doc["hint"] == h.PIN
        and doc["transfer"] == transfer.PIN
    )
    require(doc["panels"].keys() == h.YEARS.keys())
    base.counts(doc["omission"], ("count_rejects", "full", "omitted"))
    require(doc["omission"] == {"count_rejects": 1, "full": 1, "omitted": 0})
    hints, previous = h.read(), transfer.read()
    for year, r in doc["panels"].items():
        base.counts(r, FIELDS)
        prior = h.totals(hints, years=(year,))
        require(r["visits"] == prior["visits"] == 24 * r["stations"])
        require(
            r["catalogs"] == (r["stations"] + 99) // 100
            and r["weeks"] == r["catalogs"] * 24
        )
        require(
            r["direct"] == prior["direct"]
            and r["found"] == prior["found"] == r["reachable"]
        )
        require(r["episodes"] == r["reachable"] + r["unreachable"] <= r["edits"])
        require(r["direct"] <= r["regular"] <= r["found"])
        require(r["direct"] <= r["daily"] == r["found"] - r["missed_intraday"])
        require(r["paired"] <= r["same_true"] <= prior["returns"])
        require(r["same_recovered"] <= min(r["same_true"], r["missed_intraday"]))
        require(r["ticks"] <= r["edits"] + r["weeks"] and r["weeks"] <= r["ticks"])
        require(
            r["edits"]
            <= r["regular_ticks"]
            <= r["event_rows"]
            == r["edits"] + r["visits"]
        )
        require(r["visits"] <= r["regular_ticks"] <= r["full_rows"] <= r["ticks"] * 100)
        require(r["daily_rows"] == r["visits"] * 7)
        require(r["daily_acks"] <= r["acks"] <= r["weeks"])
        require(r["wrong"] == r["duplicates"] == 0)
        for key in COSTS:
            require(0 < r[key] <= r[key + "_raw"])
        if year in field.PANELS:
            old = previous["panels"][year]
            for key in (
                "stations",
                "catalogs",
                "weeks",
                "episodes",
                "unreachable",
                "same_true",
                "missed_intraday",
            ):
                require(r[key] == old[key])
            for key in ("acks", "csv", "csv_raw", "json", "json_raw"):
                require(r["daily_" + key] == old[key])
            require(r["same_recovered"] == old["same_true"] - old["same_recovered"])
    return doc


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    control = omission()
    with ProcessPoolExecutor(3, mp_context=get_context("spawn")) as workers:
        panels = dict(zip(h.YEARS, workers.map(panel, h.YEARS), strict=True))
    return check(
        {
            "panels": panels,
            "plan": PLAN_SHA,
            "credit": CREDIT,
            "hint": h.PIN,
            "transfer": transfer.PIN,
            "omission": control,
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--measure", action="store_true")
    options.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(data))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        data = read()
        if args.replay:
            require(measure() == data)
    print(totals(data))
