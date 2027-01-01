"""Fit two bounded fallback checks on earlier prices. Replay without future clocks."""

import argparse
import json
from itertools import combinations
from pathlib import Path
from typing import NamedTuple

from . import reconnect_history as source
from . import station_history as diesel
from . import surprise_history as spot

OUTPUT = spot.ROOT / "results/mobile-timing.json"
FOLLOW = OUTPUT.with_name("mobile-timing-hour.json")
SLOTS = 96
READ = 15
RESERVE = 300
LAG = 60
FIXED = {"middle_end": (48, 96), "thirds": (32, 64), "centres": (24, 72)}
CANDIDATES = tuple(combinations(range(1, SLOTS + 1), 2))
SOURCES = dict(sorted((spot.MONTHS | source.SOURCES).items()))


class Span(NamedTuple):
    start: int
    stop: int
    next_change: int | None


def first(times, prices, ceiling, limit):
    """One uninterrupted run, even if a different low price arrives."""
    start = other = None
    for t, amount in zip(times, prices, strict=True):
        if amount is not None and amount <= ceiling:
            if start is None:
                start = t
            elif other is None:
                other = t
        elif start is not None:
            return Span(start, t, other)
    return Span(start, limit, other) if start is not None else None


def load(extra, local=spot.ARCHIVE, fuel=diesel.ARCHIVE):
    spot_data = {f"spot_{k}": {} for k in (1, 5)}
    archives = {}
    for month in SOURCES:
        print("prices", month, flush=True)
        stats, days = source.archive(month, local if month < "2024-08" else extra)
        archives[month] = stats
        for k in (1, 5):
            intervals = []
            for day in days:
                for w in day:
                    p = w.prices[0] * (100 - k) // 100
                    r = first(w.times, w.prices, p, spot.DAY)
                    if r is not None:
                        intervals.append(r)
            spot_data[f"spot_{k}"][month] = (
                stats["enrolled_products"] * len(days),
                intervals,
            )
        del days
    print("fuel", flush=True)
    stats, panels = diesel.load(fuel)
    archives["diesel"] = {**stats, "sha256": diesel.DIGEST}
    station = {}
    for month, rows in zip(
        ("2025-01", "2025-04", "2025-07", "2025-11"), panels, strict=True
    ):
        spans = []
        for w in rows:
            r = first(w.times, w.totals, w.ceiling, diesel.WEEK)
            if (r.start if r else None) != w.first:
                raise ValueError("fuel replay mismatch")
            if r is not None:
                spans.append(r)
        station[month] = (len(rows), spans)
    return archives, spot_data | {"fuel": station}


def times(pair, limit):
    if (
        limit % SLOTS
        or limit // SLOTS <= READ + RESERVE
        or len(pair) != 2
        or not 1 <= pair[0] < pair[1] <= SLOTS
        or any(type(x) is not int for x in pair)
    ):
        raise ValueError("invalid schedule")
    return tuple(index * (limit // SLOTS) - READ - RESERVE for index in pair)


def bounds(interval, limit):
    """All grid indices that fit the primary discovery and action window."""
    period = limit // SLOTS
    return (
        (interval.start + READ + RESERVE + period - 1) // period,
        interval.stop // period,
    )


def fit(intervals, limit):
    """Count hits for every pair exactly using a table of interval intersections."""
    table = [[0] * (SLOTS + 2) for _ in range(SLOTS + 1)]
    for r in intervals:
        a, b = bounds(r, limit)
        if a <= b:
            table[a][b] += 1
    for a in range(1, SLOTS + 1):
        running = 0
        for b in range(SLOTS, 0, -1):
            running += table[a][b]
            table[a][b] = table[a - 1][b] + running

    def objective(pair):
        a, b = pair
        return table[a][a] + table[b][b] - table[a][b], b, -a

    return {
        k: {"slots": list(winner), "hits": objective(winner)[0]}
        for k, allowed in (
            ("shifted", [(i, i + 48) for i in range(1, 49)]),
            ("last", [(i, 96) for i in range(1, 96)]),
            ("free", CANDIDATES),
        )
        for winner in (max(allowed, key=objective),)
    }


def instant(span, schedule, room):
    """First full lookup inside this window. The final quote must precede expiry."""
    for at in schedule:
        if span.start <= at and usable(at, span.stop, room):
            return at + READ
    return None


def usable(at, stop, room):
    return at + READ < stop and at + READ + room <= stop


def score(spans, limit, slots, room):
    schedules = {k: times(v, limit) for k, v in slots.items()}
    totals = {
        k: dict.fromkeys(
            (
                "first",
                "quick",
                "won",
                "lost",
                "late",
                "brief",
                "ended",
                "beyond_last",
                "extra",
                "with_signal",
                "extra_won",
                "extra_lost",
                "delay_sum",
            ),
            0,
        )
        for k in schedules
    }
    summary = dict.fromkeys(
        ("eligible", "usable", "late", "brief", "ended", "signal"), 0
    )
    for span in spans:
        late = span.start >= limit * 3 // 4
        brief = span.stop - span.start < limit // 8
        ended = span.stop < limit
        next_change = span.next_change
        reached = next_change is not None and usable(next_change + LAG, span.stop, room)
        summary["eligible"] += 1
        summary["usable"] += usable(span.start, span.stop, room)
        summary["signal"] += reached
        summary["late"] += late
        summary["brief"] += brief
        summary["ended"] += ended
        base = instant(span, schedules["middle_end"], room) is not None
        for k, pair in schedules.items():
            when = instant(span, pair, room)
            hit = when is not None
            record = totals[k]
            record["first"] += hit
            record["beyond_last"] += span.start > pair[1]
            record["won"] += hit and not base
            record["lost"] += base and not hit
            record["extra_won"] += hit and not base and not reached
            record["extra_lost"] += base and not hit and not reached
            record["extra"] += hit and not reached
            record["with_signal"] += hit or reached
            if hit:
                record["quick"] += when < span.start + 900
                record["delay_sum"] += when - span.start
                record["late"] += late
                record["brief"] += brief
                record["ended"] += ended
    return {"opportunities": summary, "checks": totals}


def experiment(data, limit, training):
    train = list(data)[:training]
    prior = [entry for month in train for entry in data[month][1]]
    choices = fit(prior, limit)
    slots = {
        **{k: list(v) for k, v in FIXED.items()},
        **{k: d["slots"] for k, d in choices.items()},
    }
    results = {}
    for month, (n, spans) in list(data.items())[training:]:
        results[month] = {
            "watches": n,
            "ceiling_reads": 2 * n,
            "retrospective": fit(spans, limit)["free"],
            "variants": {
                str(room): score(spans, limit, slots, room) for room in (0, 300, 3600)
            },
        }
    return {
        "duration": limit,
        "slots": slots,
        "train": {
            k: {"watches": data[k][0], "eligible": len(data[k][1])} for k in train
        },
        "fitted": choices,
        "holdout": results,
    }


def protect(spans, limit):
    """Adapt the last deadline alone, then both checks, for a known action window."""
    a, b = times(FIXED["middle_end"], limit)
    room = 3600
    delta = room - RESERVE
    schedules = {
        "fixed": (a, b),
        "move_last": (a, b - delta),
        "move_both": (a - delta, b - delta),
    }
    out = {
        k: {
            "start": list(schedule),
            "hits": 0,
            "won": 0,
            "lost": 0,
            "ended": 0,
            "quick": 0,
            "late": 0,
            "first_slot": 0,
        }
        for k, schedule in schedules.items()
    }
    for s in spans:
        original = instant(s, schedules["fixed"], room) is not None
        for k, pair in schedules.items():
            row = out[k]
            result = instant(s, pair, room)
            received = result is not None
            row["hits"] += received
            row["won"] += received and not original
            row["lost"] += original and not received
            if received:
                row["quick"] += result < s.start + 900
                row["ended"] += s.stop < limit
                row["late"] += s.start >= limit * 3 // 4
                row["first_slot"] += result == pair[0] + READ
    return out


def measure(extra, local, fuel):
    archives, panels = load(extra, local, fuel)
    out = {"source": archives}
    extra_hour = {}
    for label, panel in panels.items():
        print("scoring", label, flush=True)
        out[label] = experiment(
            panel,
            diesel.WEEK if label == "fuel" else spot.DAY,
            2 if label == "fuel" else 3,
        )
        extra_hour[label] = {
            m: protect(panel[m][1], out[label]["duration"])
            for m in out[label]["holdout"]
        }
    return out, extra_hour


def verify(data, follow):
    """Check identities and budget conservation without the original archives."""

    def expect(v):
        if not v:
            raise ValueError("inconsistent fallback evidence")

    expect(set(data) == {"source", "spot_1", "spot_5", "fuel"})
    expect(set(follow) == set(data) - {"source"})
    source_data = data["source"]
    expect(source_data["diesel"]["sha256"] == diesel.DIGEST)
    for m, (days, pin) in SOURCES.items():
        row = source_data[m]
        expect(
            row["sha256"] == pin
            and row["days"] == days
            and row["selected"] <= row["rows"]
        )
    for key in follow:
        d = data[key]
        fuel = key == "fuel"
        limit = diesel.WEEK if fuel else spot.DAY
        expect(limit == d["duration"])
        calendar = (
            ["2025-01", "2025-04", "2025-07", "2025-11"] if fuel else list(SOURCES)
        )
        split = len(calendar) // 2
        expect(
            sorted(d["train"]) == calendar[:split]
            and sorted(d["holdout"]) == calendar[split:]
        )
        expect(sorted(follow[key]) == calendar[split:])
        for name, slot in d["slots"].items():
            times(slot, limit)
            expect(
                slot
                == (list(FIXED[name]) if name in FIXED else d["fitted"][name]["slots"])
            )
        for m, trial in d["holdout"].items():
            expect(trial["ceiling_reads"] == trial["watches"] * 2)
            if not fuel:
                expect(
                    trial["watches"]
                    == source_data[m]["days"] * source_data[m]["enrolled_products"]
                )
            expect(set(trial["variants"]) == {"0", "300", "3600"})
            for room, rows in trial["variants"].items():
                stats = rows["opportunities"]
                n = stats["eligible"]
                expect(0 <= stats["signal"] <= stats["usable"] <= n <= trial["watches"])
                totals = rows["checks"]
                ref = totals["middle_end"]
                expect(set(totals) == set(d["slots"]))
                for name, v in totals.items():
                    expect(
                        all(type(count) is int and count >= 0 for count in v.values())
                    )
                    expect(v["quick"] <= v["first"] <= stats["usable"])
                    expect(v["first"] == ref["first"] + v["won"] - v["lost"])
                    expect(
                        v["extra"] == ref["extra"] + v["extra_won"] - v["extra_lost"]
                    )
                    expect(
                        v["first"]
                        <= v["with_signal"]
                        == v["extra"] + stats["signal"]
                        <= stats["usable"]
                    )
                    expect(
                        all(
                            v[group] <= min(stats[group], v["first"])
                            for group in ("late", "brief", "ended")
                        )
                    )
                    expect(v["first"] + v["beyond_last"] <= n)
                    expect(
                        v["first"] <= trial["variants"]["0"]["checks"][name]["first"]
                    )
                    if room == "300":
                        expect(v["first"] <= trial["retrospective"]["hits"])
            hour = follow[key][m]
            expect(
                hour["fixed"]["hits"]
                == trial["variants"]["3600"]["checks"]["middle_end"]["first"]
            )
            expect(hour["move_last"]["lost"] == 0)
            for v in hour.values():
                expect(v["hits"] == hour["fixed"]["hits"] + v["won"] - v["lost"])
                expect(
                    v["hits"] <= trial["variants"]["3600"]["opportunities"]["usable"]
                )


def write_or_compare(path, data):
    if not path.exists():
        with path.open("x") as stream:
            json.dump(data, stream, sort_keys=True, indent=2)
            stream.write("\n")
    elif json.loads(path.read_bytes()) != data:
        raise SystemExit("Unexpected replay of " + path.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--extra", type=Path)
    cli.add_argument("--spot", type=Path, default=spot.ARCHIVE)
    cli.add_argument("--fuel", type=Path, default=diesel.ARCHIVE)
    args = cli.parse_args()
    if args.extra is not None:
        data, extra_hour = measure(args.extra, args.spot, args.fuel)
        verify(data, extra_hour)
        write_or_compare(OUTPUT, data)
        write_or_compare(FOLLOW, extra_hour)
    verify(json.loads(OUTPUT.read_bytes()), json.loads(FOLLOW.read_bytes()))
