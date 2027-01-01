"""Offline trigger policies on observed public market updates. No alert dispatch."""

import argparse
import json
from bisect import bisect_left, bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from itertools import groupby, pairwise
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple

from tools import offerwatch_renew_pricecast as cast

from . import catch_renew_livecross_data as cross

ROOT = cross.ROOT
PLAN = ROOT / "research/catch-renew-quietbell-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-quietbell-data.json"
PIN = "5ebb8b26e2998ab7cdfaeedb6e1db964139a8434772e175f7064b58996c766bd"
WIDTHS = (1, 4, 16, 64)
RATIOS = (99, 100)
LAGS = (1000, 60000, 3600000)
HOLDS = (1000, 60000)
TTLS = (3000, 3600000, 0)
UNIT = 1000000
PING = 120000
EVERY = 32
PHASES = 32
DAY = 86400
data = cross.data
fg = cast.fg


def check(ok):
    if not ok:
        raise ValueError("inconsistent local wake evidence")


class Episode(NamedTuple):
    start: int
    end: int | None
    rows: list
    index: int

    def limit(self, horizon, ttl):
        stop = min(horizon, self.end) if self.end is not None else horizon
        return min(stop, self.start + ttl) if ttl else stop


def episodes(rows, cap):
    """A known positive high immediately before an affordable value is required."""
    check(cap >= 1 and rows and rows[0][0] == 0)
    result = []
    i = None
    for j in range(1, len(rows)):
        t, amount = rows[j]
        prev = rows[j - 1][1]
        if i is not None and (amount is None or amount > cap):
            result.append(Episode(rows[i][0], t, rows, i))
            i = None
        if prev is not None and amount is not None and prev > cap >= amount:
            i = j
    if i is not None:
        result.append(Episode(rows[i][0], None, rows, i))
    return result


def fresh(times, now):
    index = bisect_right(times, now)
    return now - (times[index - 1] if index else 0) < 3000


def active_again(entries, lag, horizon):
    result = 0
    for row in entries:
        for i, e in enumerate(row):
            t = e.start + lag
            if e.end is None or t < e.end or t >= horizon:
                continue
            j = bisect_right(row, t, key=lambda rec: rec.start) - 1
            result += j > i and t < row[j].limit(horizon, 0)
    return result


def delayed(events, lag, horizon, times):
    """Only the original episode can validate a submitted request."""
    result = Counter(
        valid=0,
        closed=0,
        truncated=0,
        newAmount=0,
        returnedAmount=0,
        insideAgain=0,
        current=0,
    )
    for event in events:
        ready = event.start + lag
        if event.end is not None and ready >= event.end:
            result["closed"] += 1
            continue
        if ready >= horizon:
            result["truncated"] += 1
            continue
        result["valid"] += 1
        result["current"] += fresh(times, ready)
        j = bisect_right(event.rows, ready, key=lambda row: row[0]) - 1
        if j != event.index:
            result[
                "newAmount"
                if event.rows[j][1] != event.rows[event.index][1]
                else "returnedAmount"
            ] += 1
    return result


def scaled(n, den):
    """Integer millionths of one expected event, rounded per account."""
    return (2 * n * UNIT + den) // (2 * den)


def periodic(events, times, horizon, requests, ttl, lag):
    """Uniform cyclic phase among equal-count clock or release-index schedules."""
    n = len(times)
    check(horizon > 0 and 0 < requests <= n)
    clock = calendar = free = 0
    for e in events:
        end = e.limit(horizon, ttl)
        free += min(horizon, requests * (end - e.start))
        latest = max(e.start, end - lag)
        clock += min(horizon, requests * (latest - e.start))
        eligible = bisect_left(times, latest) - bisect_left(times, e.start)
        calendar += min(n, requests * eligible)
    return {
        "clock": scaled(clock, horizon),
        "zeroLag": scaled(free, horizon),
        "calendar": scaled(calendar, n),
    }


def bound(events, horizon, ttl, lag):
    """Greedy latest feasible integer instant; assumes knowledge of future exits."""
    intervals = sorted((e.limit(horizon, ttl) - lag - 1, e.start) for e in events)
    calls = possible = 0
    now = -1
    for hi, lo in intervals:
        if hi < lo:
            continue
        possible += 1
        if lo > now:
            calls += 1
            now = hi
    return calls, possible


def bundle(events, horizon, hold, lag):
    """A timer starts on the first eligible entry, not each subsequent one."""
    target = -1
    calls = valid = fresh = hour = truncated = 0
    for e in events:
        if e.start > target:
            target = e.start + hold
            calls += 1
        done = target + lag
        if done < e.limit(horizon, 0):
            valid += 1
            fresh += done < e.start + 3000
            hour += done < e.start + 3600000
        elif done >= horizon and (e.end is None or done < e.end):
            truncated += 1
    return {
        "calls": calls,
        "valid": valid,
        "fresh": fresh,
        "hour": hour,
        "truncated": truncated,
    }


def due(times, horizon, requests, phase):
    """Hold a pending timer until a fresh board arrives; coalesce identical wakes."""
    calls = []
    for j in range(requests):
        tick = (j * horizon + phase) // requests
        if fresh(times, tick):
            target = tick
        else:
            i = bisect_right(times, tick)
            if i == len(times):
                break
            target = times[i]
        if not calls or target != calls[-1]:
            calls.append(target)
    return calls


def pending(events, times, horizon, requests, phases=PHASES):
    result = Counter(
        calls=0,
        valid=0,
        hour=0,
        fresh=0,
        periodOverDay=int(horizon > requests * 86400000),
    )
    lag = LAGS[0]
    for k in range(phases):
        phase = ((2 * k + 1) * horizon) // (2 * phases)
        wakes = due(times, horizon, requests, phase)
        result["calls"] += len(wakes)
        for e in events:
            i = bisect_left(wakes, e.start)
            if i == len(wakes):
                continue
            done = wakes[i] + lag
            if done < e.limit(horizon, 0) and fresh(times, done):
                result["valid"] += 1
                result["hour"] += done < e.start + 3600000
                result["fresh"] += done < e.start + 3000
    return result


def arm():
    return {
        "counts": Counter(
            events=0, calls=0, silent=0, coincident=0, repeated=0, multi=0, everItems=0
        ),
        "period": {
            str(p): Counter(clock=0, calendar=0, zeroLag=0, minimum=0, possible=0)
            for p in TTLS
        },
        "bundle": {
            str(h): Counter(calls=0, valid=0, fresh=0, hour=0, truncated=0)
            for h in HOLDS
        },
    }


def account(out, items, times, horizon):
    """One device monitors 'items'; the wall-clock order is shared by its board."""
    events = sorted((e for seq in items for e in seq), key=lambda e: e.start)
    if not events:
        out["counts"]["silent"] += 1
        return
    grouped = Counter(e.start for e in events)
    calls = len(grouped)
    if "pending" in out:
        out["pending"].update(pending(events, times, horizon, calls))
    out["counts"].update(
        events=len(events),
        calls=calls,
        coincident=len(events) - calls,
        multi=sum(n > 1 for n in grouped.values()),
        repeated=sum(max(0, len(seq) - 1) for seq in items),
        everItems=sum(bool(seq) for seq in items),
    )
    for ttl in TTLS:
        stats = out["period"][str(ttl)]
        stats.update(periodic(events, times, horizon, calls, ttl, LAGS[0]))
        minimum, possible = bound(events, horizon, ttl, LAGS[0])
        stats.update(minimum=minimum, possible=possible)
    for hold in HOLDS:
        out["bundle"][str(hold)].update(bundle(events, horizon, hold, LAGS[0]))


def pings(times, horizon):
    return sum(max(0, (b - a - 1) // PING) for a, b in pairwise([0, *times, horizon]))


def wire(group, series, clock, horizon):
    """Measure actual complete SSE frames only on fixed, preselected groups."""
    scope = fg.Market(
        "public",
        "zone",
        f"g{group}",
        tuple(f"p{i:02d}" for i in range(len(series))),
        clock.origin + horizon + 3000,
    )
    values = [seq[0][1] for seq in series]
    initial = fg.Quote(scope, 1, clock.origin, tuple(values))
    frame = cast.event(initial)
    quote = cast.receive(scope, frame, now=initial.at)
    check(quote == initial)
    out = Counter(first=len(frame), edits=0, frames=1)
    updates = sorted(
        (t, i, value) for i, seq in enumerate(series) for t, value in seq[1:]
    )
    for t, rows in groupby(updates, key=lambda u: u[0]):
        for _, i, value in rows:
            values[i] = value
        new = fg.Quote(scope, quote.revision + 1, clock.origin + t, tuple(values))
        frame = cast.event(new, quote)
        quote = cast.receive(scope, frame, quote, now=new.at)
        check(quote == new)
        out.update(frames=1, edits=len(frame))
    return out


def sample_cost():
    return Counter(boards=0, frames=0, first=0, edits=0, keepBytes=0)


def device():
    return {
        "work": Counter(
            accounts=0, public=0, interest=0, down=0, quietDown=0, scans=0, pings=0
        ),
        "sample": sample_cost(),
        **{str(r): arm() for r in RATIOS},
    }


def analyze(name, items, clock):
    items.sort()
    horizon = clock.at(clock.duration) - clock.origin
    audit = Counter(
        items=len(items), groups=0, changes=0, down=0, releases=0, keep=0, atEnd=0
    )
    gates = {str(w): device() for w in WIDTHS}
    for g in gates.values():
        g["99"]["pending"] = Counter(calls=0, valid=0, hour=0, fresh=0, periodOverDay=0)
    truth = {str(r): {str(l): Counter() for l in LAGS} for r in RATIOS}
    source_sample = sample_cost()
    for start in range(0, len(items), 64):
        group = start // 64
        block = items[start : start + 64]
        series = [[(clock.at(t) - clock.origin, p) for t, p in k.prices] for k in block]
        changes = [{t for t, _ in seq[1:]} for seq in series]
        falls = [
            {t for (_, high), (t, low) in pairwise(seq) if high and low and high > low}
            for seq in series
        ]
        times = sorted(set().union(*changes))
        check(not times or 0 < times[0] <= times[-1] <= horizon)
        keep = pings(times, horizon)
        audit.update(
            groups=1,
            changes=sum(map(len, changes)),
            down=sum(map(len, falls)),
            releases=len(times),
            keep=keep,
            atEnd=int(bool(times) and times[-1] == horizon),
        )
        example = None
        if group % EVERY == 0:
            example = wire(group, series, clock, horizon)
            check(example["frames"] == 1 + len(times))
            example.update(boards=1, keepBytes=keep * len(cast.PING))
            source_sample.update(example)
        candidates = {}
        for r in RATIOS:
            entries = [episodes(seq, max(1, seq[0][1] * r // 100)) for seq in series]
            candidates[r] = entries
            for lag in LAGS:
                counts = delayed(
                    (e for row in entries for e in row), lag, horizon, times
                )
                counts["insideAgain"] = active_again(entries, lag, horizon)
                truth[str(r)][str(lag)].update(counts)
        for width in WIDTHS:
            out = gates[str(width)]
            for j in range(0, len(series), width):
                selected = slice(j, j + width)
                interested = len(set().union(*changes[selected]))
                declines = len(set().union(*falls[selected]))
                out["work"].update(
                    accounts=1,
                    public=len(times),
                    interest=interested,
                    down=declines,
                    quietDown=int(not declines),
                    scans=len(series[selected]) * len(times),
                    pings=keep,
                )
                if example is not None:
                    out["sample"].update(example)
                for r in RATIOS:
                    account(out[str(r)], candidates[r][selected], times, horizon)
    return {
        "audit": audit,
        "durationMs": horizon,
        "sample": source_sample,
        "delays": truth,
        "devices": gates,
    }


def panels(folder, name, audit):
    wool = name == "wool"
    mark = 6 if wool else 18
    reader = data.wool_panel if wool else data.digital_panel
    series = []
    stamps = []
    for meta in data.entries(name):
        table, _, at = reader(folder, meta, audit)
        series.append({k: cross.retail.amount(v, wool) for k, v in table.items()})
        stamps.append(at)
    audit["panels"] = len(series)
    items = []
    for key, value in series[mark - 1].items():
        if value:
            seq = [(i, r.get(key)) for i, r in enumerate(series)]
            items.append(cross.prepare(name, key, seq, mark - 1, len(series)))
    return {
        name: analyze(
            name,
            items,
            cross.Timeline(
                len(series) - mark, stamps[mark - 1], tuple(stamps[mark - 1 :])
            ),
        )
    }


def monthly(folder, name):
    records, audit = cross.spot.open_prices(folder, name)
    items = [
        cross.prepare(name, key, seq, 2 * DAY, 30 * DAY) for key, seq in records.items()
    ]
    origin = (date.fromisoformat(name + "-03") - date(1970, 1, 1)).days * DAY * 1000
    return {
        "audit": audit,
        "groups": {name: analyze(name, items, cross.Timeline(28 * DAY, origin))},
    }


def stations(folder, audit):
    audit["raw"], records = cross.gas.fuel_rows(folder)
    groups = {}
    begin = 28 * DAY - 36000
    for name in cross.FUELS:
        items = []
        for key, events in records[name].items():
            seq = [(t * 60, v or None) for t, v in cross.gas.timeline(events, audit)]
            item = cross.prepare(name, key, seq, begin, begin + 336 * DAY)
            if item is not None:
                items.append(item)
        groups[name] = analyze(
            name, items, cross.Timeline(336 * DAY, (1735689600 + begin) * 1000)
        )
    return groups


def market(folder, name):
    if name in cross.AWS:
        return monthly(folder, name)
    audit = Counter()
    return {
        "audit": audit,
        "groups": stations(folder, audit)
        if name == "fuel"
        else panels(folder, name, audit),
    }


def sources():
    text = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(text.count(tag) == 1)
    src = cross.sources()
    desc = "Public market changes, simulated local cohorts, wake filters, lag and equal-budget periodic schedules."
    return {
        "script": data.digest(text.replace(tag, b"PIN = " + b'""')),
        "plan": data.digest(PLAN.read_bytes()),
        "extension": data.digest(
            PLAN.with_name("catch-renew-quietbell-data-extension.ko.md").read_bytes()
        ),
        "inputs": {n: v | {"changes": desc} for n, v in src["inputs"].items()},
        "readers": src["readers"]
        | {cross.__name__: data.digest(Path(cross.__file__).read_bytes())},
        "assumptions": {
            "widths": list(WIDTHS),
            "thresholds": list(RATIOS),
            "lagMs": list(LAGS),
            "pingMs": PING,
            "pingBytes": len(cast.PING),
            "sampleEvery": EVERY,
            "pendingPhases": PHASES,
            "expectedUnit": UNIT,
        },
    }


def raw(folder):
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        jobs = {name: pool.submit(market, folder, name) for name in cross.FEEDS}
        return {
            "sources": sources(),
            "markets": {name: job.result() for name, job in jobs.items()},
        }


def natural(row):
    check(all(type(value) is int and value >= 0 for value in row.values()))


def verify_delivery(table, events):
    previous = events
    for lag in LAGS:
        z = table[str(lag)]
        natural(z)
        check(z["valid"] + z["closed"] + z["truncated"] == events)
        check(z["newAmount"] + z["returnedAmount"] <= z["valid"] <= previous)
        check(z["current"] <= z["valid"])
        check(z["insideAgain"] <= z["closed"])
        previous = z["valid"]
    check(table["1000"]["current"] == table["1000"]["valid"])


def verify_arm(arm, work, events, active):
    c = arm["counts"]
    natural(c)
    check(
        c["events"]
        == events
        == c["calls"] + c["coincident"]
        == c["everItems"] + c["repeated"]
    )
    check(c["multi"] <= min(c["coincident"], c["calls"]))
    check(work["quietDown"] <= c["silent"] <= work["accounts"])
    check(work["accounts"] - c["silent"] <= c["calls"] <= work["down"])
    check(arm["period"].keys() == set(map(str, TTLS)))
    old_min = c["calls"]
    old_hits = old_zero = old_calendar = 0
    for p in TTLS:
        r = arm["period"][str(p)]
        natural(r)
        check(r["possible"] == active and r["minimum"] <= min(active, old_min))
        check(old_hits <= r["clock"] <= active * UNIT)
        check(old_calendar <= r["calendar"] <= active * UNIT)
        check(r["clock"] <= r["zeroLag"] <= events * UNIT and r["zeroLag"] >= old_zero)
        old_min, old_hits, old_zero, old_calendar = (
            r["minimum"],
            r["clock"],
            r["zeroLag"],
            r["calendar"],
        )
    agg = c["calls"]
    for hold in HOLDS:
        z = arm["bundle"][str(hold)]
        natural(z)
        check(z["calls"] <= agg and z["fresh"] <= z["hour"] <= z["valid"] <= active)
        check(z["truncated"] + z["valid"] <= events)
        agg = z["calls"]
    if "pending" in arm:
        z = arm["pending"]
        natural(z)
        check(z["periodOverDay"] <= work["accounts"] - c["silent"])
        check(z["calls"] <= c["calls"] * PHASES)
        check(z["fresh"] <= z["hour"] <= z["valid"] <= active * PHASES)


def verify_group(g, prior):
    a = g["audit"]
    natural(a)
    n = a["items"]
    check(n == prior["items"] and a["changes"] == prior["changes"])
    check(g["durationMs"] > 0 and a["groups"] == (n + 63) // 64)
    check(a["releases"] <= a["changes"] and a["down"] <= a["changes"])
    compare = next(iter(prior["intervals"].values()))
    check(a["releases"] == compare["audit"]["frames"])
    sample = g["sample"]
    natural(sample)
    check(sample["boards"] == (a["groups"] + EVERY - 1) // EVERY)
    check(sample["boards"] <= sample["frames"] <= a["groups"] + a["releases"])
    check(sample["first"] > 0 and sample["keepBytes"] <= a["keep"] * len(cast.PING))
    for r in map(str, RATIOS):
        verify_delivery(g["delays"][r], compare[r]["events"])
    previous = None
    for width in WIDTHS:
        cell = g["devices"][str(width)]
        w = cell["work"]
        natural(w)
        check(w["accounts"] == (n + width - 1) // width)
        check(w["public"] >= w["interest"] >= w["down"])
        check(w["scans"] == g["devices"]["1"]["work"]["public"])
        if width == 1:
            check(w["interest"] == a["changes"] and w["down"] == a["down"])
        if width == 64:
            check(w["public"] == w["interest"] == a["releases"])
            check(w["pings"] == a["keep"] and cell["sample"] == sample)
        for r in map(str, RATIOS):
            active = g["delays"][r]["1000"]["valid"]
            verify_arm(cell[r], w, compare[r]["events"], active)
            check(cell[r]["counts"]["everItems"] == compare[r]["itemsWithEvents"])
            if width == 1:
                check(cell[r]["counts"]["coincident"] == 0)
            if previous is not None:
                check(cell[r]["counts"]["calls"] <= previous[r]["counts"]["calls"])
        if previous is not None:
            for metric in ("accounts", "public", "interest", "down", "pings"):
                check(w[metric] <= previous["work"][metric])
        natural(cell["sample"])
        for metric, value in cell["sample"].items():
            check(sample[metric] <= value <= sample[metric] * (64 // width))
        previous = cell


def verify(doc):
    check(doc["sources"] == sources())
    prior = cross.read()["markets"]
    check(doc["markets"].keys() == prior.keys())
    for key, m in doc["markets"].items():
        check(
            m["audit"] == prior[key]["audit"]
            and m["groups"].keys() == prior[key]["groups"].keys()
        )
        for name, g in m["groups"].items():
            verify_group(g, prior[key]["groups"][name])


def read():
    raw_data = OUT.read_bytes()
    check(data.digest(raw_data) == PIN)
    doc = json.loads(raw_data)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    for source in doc["markets"].values():
        for name, g in source["groups"].items():
            c = g["devices"]["64"]
            r = c["99"]
            print(
                name,
                "public",
                c["work"]["public"],
                "decreases",
                c["work"]["down"],
                "entries",
                r["counts"]["calls"],
                "1s hit",
                g["delays"]["99"]["1000"]["valid"],
                "periodic 1h expected",
                round(r["period"]["3600000"]["clock"] / UNIT, 2),
            )


if __name__ == "__main__":
    main()
