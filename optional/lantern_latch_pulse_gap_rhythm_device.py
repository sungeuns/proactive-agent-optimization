"""Compare actual local planner and restartable watch results with the interval replay."""

import argparse
import hashlib
import json
from bisect import bisect_right
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_board as app
from . import lantern_latch_pulse_gap_rhythm_years as data

clock, base = data.rhythm.helper, data.base
DAY, WEEK = clock.DAY, 7 * clock.DAY
STEM = data.rhythm.STEM + "-device"
FILE = data.source.ROOT / "results/measured" / f"{STEM}.json"
PIN = "53e3bfdaa8970bdbe29cae77f4183e74c6bc89b4c3dc56e3a2b4473c92ab8983"
ARMS = ("mid", "public")


def interval(stations, start, stop):
    """Keep the price at the left boundary, including any change at that instant."""
    initial, events = {}, []
    for index, (times, values) in enumerate(stations):
        sku = f"P{index:02d}"
        left = bisect_right(times, start)
        require(left > 0)
        initial[sku] = values[left - 1]
        for i in range(left, bisect_right(times, stop)):
            if values[i] != values[i - 1]:
                events.append((times[i] - start, sku, values[i - 1], values[i]))
    return initial, sorted(events)


def advice(stations, start, when):
    initial, events = interval(stations, start - clock.WINDOW, start)
    opening = when - timedelta(days=28)
    prices = initial.copy()
    lines = [app.journal.HEADER.decode()]
    for t, sku, before, after in events:
        require(prices[sku] == before)
        prices[sku] = after
        stamp = (opening + timedelta(seconds=t)).isoformat()
        lines.append(f"{len(lines)},{stamp},{sku},{before} KRW,{after} KRW")
    raw = ("\n".join(lines) + "\n").encode()
    closing = app.sheet(prices, when)
    reply = clock.hours(1, len(events), app.sheet(initial, opening), raw, closing)
    require(not reply["scheduled"] and not reply["sent"] and not reply["may_display"])
    require(
        reply["through"] == when.isoformat()
        and reply["history_seconds"] == clock.WINDOW
    )
    return reply, closing


def replay_week(stations, year, week, folder, result):
    start = base.START + week * WEEK
    when = datetime(int(year), 4, 14, tzinfo=clock.KST) + timedelta(weeks=week)
    plan, opening = advice(stations, start, when)
    h, minute = map(int, plan["daily_kst"][0].split(":"))
    require(0 <= h < 24 and minute == 30)
    result["hours"][h] += 1
    result["samples"] += plan["samples"]
    queries = {
        name: {day * DAY + hour * 3600 + 1800 for day in range(7)} | {WEEK}
        for name, hour in (("mid", 12), ("public", h))
    }
    prices, events = interval(stations, start, start + WEEK)
    require(app.sheet(prices, when) == opening)
    caps = {f"P{i:02d}": values[0] - 20 for i, (_, values) in enumerate(stations)}
    previous, seen = {}, {}
    for k in ARMS:
        app.gap.enroll(folder / k, "shop", 1, caps, opening)
        previous[k], seen[k] = prices.copy(), set()
    active = {}
    pos, first, raw, token = 0, 1, b"", None
    result["edits"] += len(events)
    # Both watches see a single shared file. Each one advances only at its own ticks.
    for tick in sorted(set.union(*queries.values())):
        left = pos
        while pos < len(events) and events[pos][0] <= tick:
            t, sku, old, new = events[pos]
            require(prices[sku] == old)
            if old > caps[sku] >= new:
                active[sku] = t
                result["episodes"] += 1
            elif new > caps[sku]:
                active.pop(sku, None)
            prices[sku] = new
            pos += 1
        if left < pos:
            opening, line = app.publish(
                when, events[left:pos], prices, opening, first, tick
            )
            raw += line
            token = app.board.seal(raw)
            first = app.board.parse(token).through
            result["lines"] += 1
        for k in ARMS:
            if tick not in queries[k]:
                continue
            row = result[k]
            row["requests"] += 1
            new = {
                sku: prices[sku] for sku, t in active.items() if (sku, t) not in seen[k]
            }
            visible = {
                sku
                for sku, cap in caps.items()
                if previous[k][sku] > cap >= prices[sku]
            }
            require(visible <= new.keys())
            if token is not None:
                app.visit(row, folder / k, token, raw, new, len(visible))
            else:
                require(not new)
            for sku in new:
                if tick - active[sku] <= 10800:
                    row["within3h"] += 1
                    row["current3h"] += sku in visible
            previous[k] = prices.copy()
            seen[k].update(active.items())
    require(pos == len(events))


def check(doc):
    require(
        set(doc) == {"plan", "source", "years"}
        and doc["source"] == data.PIN
        and doc["plan"] == data.PLAN_SHA
    )
    require(doc["years"].keys() == data.YEARS.keys())
    prior = data.read()
    for year, group in doc["years"].items():
        ref = data.totals(prior, selected=(year,), sample=True)
        require(set(group) == {"episodes", "edits", "lines", "hours", "samples", *ARMS})
        require(
            all(
                type(group[key]) is int and group[key] >= 0
                for key in ("episodes", "edits", "lines", "samples")
            )
        )
        require(
            group["samples"] == ref["public_samples"]
            and group["hours"] == ref["arms"]["public"]["phase_counts"]
        )
        require(
            group["episodes"] == ref["episodes"]
            and 0 < group["lines"] <= group["edits"]
        )
        for k in ARMS:
            target = ref["arms"][k]
            row = group[k]
            base.counts(row, (*app.FIELDS, "within3h", "current3h"))
            require(row["requests"] == ref["requests"] and not row["failed"])
            require(row["updates"] == row["retries"] <= row["requests"])
            require(row["resumed"] <= row["updates"] <= group["lines"])
            require(0 < row["suffix_bytes"] <= row["full_bytes"])
            require(row["acks"] <= min(row["history"], row["updates"]))
            require(row["history"] == target["found"])
            for key in ("current", "within3h", "current3h"):
                require(row[key] == target[key])
        require(group["public"]["suffix_bytes"] == group["mid"]["suffix_bytes"])
    return doc


def measure():
    doc = {"plan": data.PLAN_SHA, "source": data.PIN, "years": {}}
    for year in data.YEARS:
        group = doc["years"][year] = {
            "episodes": 0,
            "edits": 0,
            "lines": 0,
            "hours": [0] * 24,
            "samples": 0,
        }
        for k in ARMS:
            group[k] = dict.fromkeys((*app.FIELDS, "within3h", "current3h"), 0)
        stations = data.sample(year)
        for week in range(4, 24):
            with TemporaryDirectory() as folder:
                replay_week(stations, year, week, Path(folder).resolve(), group)
    return check(doc)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == base.canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        result = measure()
        with FILE.open("xb") as stream:
            stream.write(base.canonical(result))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        result = read()
        if args.replay:
            require(measure() == result)
    print(result["years"])
