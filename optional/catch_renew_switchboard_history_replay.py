"""Replay public state with separate eligibility and continuous-load populations."""

from array import array
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from itertools import pairwise

from .catch_renew_bulletin_history_replay import cohort_rows
from .catch_renew_watchlist_history import WEEK, need, source

PERIODS = (5, 60, 300)
HOUR = 3600
# Maximum one file check plus a fixed hold, in milliseconds.
CASES = {
    "tick": 105,
    "hold5": 5000,
    "hold30": 30000,
    "hold60": 60000,
    "lost": 105,
    "silent": 105,
    "reserved": 0,
}


def batch(times, hold, mode):
    end = -1
    for t in times:
        if mode == "silent" or (mode == "lost" and (t // 60) % 20 in (0, 3, 11, 12)):
            continue
        if t * 1000 > end:
            end = t * 1000 + hold
            yield end


LIVE = {"live": "tick", "liveLost": "lost", "liveSilent": "silent"}


def automatic(opened, end, ticks):
    """Fresh read after 80ms. A trigger during the hold is covered by that fetch."""
    cadence = 300080
    stop = end * 1000
    reads = array("q")
    due = opened * 1000 + 80
    for trigger in ticks:
        observed = trigger - 80
        if due - 80 <= observed:
            reads.extend(range(due, min(stop, observed + 81), cadence))
            if not reads or reads[-1] >= stop - 1:
                return reads
            due = reads[-1] + cadence
        if reads and trigger - 105 <= reads[-1]:
            continue
        if trigger >= stop:
            break
        reads.append(trigger)
        due = trigger + cadence
    reads.extend(range(due, stop, cadence))
    return reads


def keepalives(reads, start, end, interval=2000):
    """Reset the heartbeat timer after every message. Ties go to the response."""
    start = start * 1000
    stop = end * 1000
    lo = bisect_left(reads, start - 350)
    hi = bisect_left(reads, stop - 350)
    last = reads[lo - 1] + 350 if lo else start
    count = -((start - last - 1) // interval) if lo else 0
    if hi > lo:
        count += (reads[lo] + 350 - last - 1) // interval
        count += sum((b - a - 1) // interval for a, b in pairwise(reads[lo:hi]))
        last = reads[hi - 1] + 350
    return count + (stop - last - 1) // interval


def clock(t, period, phase=0):
    return 1000 * (t + (phase - t) % period)


def hit(row, entered, end, read):
    arrived = read + 350
    if arrived >= 1000 * min(end, row.end, entered + WEEK):
        return None
    return arrived - row.start * 1000


def outcomes(rows, groups, keys, locations, schedules, end):
    grid = {
        k: {g: Counter() for g in groups} for k in [*CASES, *LIVE, *map(str, PERIODS)]
    }
    for g, i, entered in keys:
        row = rows[i]
        t = row.start
        reads = {str(p): clock(t, p, entered) for p in PERIODS}
        for k, times in schedules[locations[row.sku]].items():
            j = bisect_left(times, t * 1000)
            first = times[j] if j < len(times) else end * 1000
            reads[k] = first if k in LIVE else min(clock(t, 300), first)
        for k, read in reads.items():
            lag = hit(row, entered, end, read)
            if lag is None:
                continue
            dst = grid[k][g]
            dst["open"] += 1
            dst["observedAgain"] += int(lag <= (row.last - t) * 1000)
            for p in PERIODS:
                dst[str(p)] += int(lag < p * 1000)
    return grid


def cost(start, end, drops, events):
    """Count [start,end) reads without iterating through years of steady clocks."""
    moves = Counter({start: 0, end: 0})
    for row in drops:
        if row.end > start and row.start < end:
            moves[max(start, row.start)] += 1
            moves[min(end, row.end)] -= 1
    points = sorted(moves)
    load = Counter(seconds=end - start, shops=1, keepalives=(end - start - 1) // 2)
    # Expected client reconnects in complete one-hour windows after hour one.
    resume = start + HOUR
    stop = start + (end - start) // HOUR * HOUR
    load["rejoins"] = max(0, (stop - resume) // HOUR)
    active, states = 0, []
    for a, b in pairwise(points):
        active += moves[a]
        states.append(active)
        load["rowSeconds"] += active * (b - a)
        load["rejoinRowSeconds"] += active * max(0, min(stop, b) - max(resume, a))
        for p in PERIODS:
            n = (b - 1) // p - (a - 1) // p + int(a == start and a % p != 0)
            load[f"get{p}"] += n
            load[f"rows{p}"] += n * active
        for key in LIVE:
            times = events[key]
            n = bisect_left(times, b * 1000) - bisect_left(times, a * 1000)
            load[key] += n
            load[f"rows{key}"] += n * active
    load["beats25"] = keepalives(events["live"], start, end, 25000)
    for k, times in events.items():
        if k in LIVE:
            load[f"beats{k}"] = keepalives(times, start, end)
            continue
        load[k] = load[f"rows{k}"] = 0
        for ms in times:
            if not start * 1000 <= ms < end * 1000:
                continue
            if ms % 300000 == 0 or ms == start * 1000:
                continue
            load[k] += 1
            load[f"rows{k}"] += states[bisect_right(points, ms // 1000) - 1]
    return load


def simulate(name, data, ticks, baseline):
    audit = {g: Counter() for g in baseline["cohorts"]}
    keys = list(cohort_rows(data, source.cohort(name), audit))
    need(audit == baseline["cohorts"] and data.audit == baseline["inputs"])
    locations = {k: rank // 1000 for k, (rank, _) in data.launch.items()}
    launches, schedules = {}, {}
    signs, drops = defaultdict(set), defaultdict(list)
    for sku, (_, t) in data.launch.items():
        shop = locations[sku]
        launches[shop] = max(WEEK, min(t, launches.get(shop, t)))
        signs[shop].update(ticks.get(sku, ()))
    for r in data.rows:
        drops[locations[r.sku]].append(r)
        if r.start >= WEEK:
            need(r.start in signs[locations[r.sku]])
    load, peak, high, hours = Counter(), None, -1, []
    for shop, opened in sorted(launches.items()):
        times = sorted(signs[shop])
        reserved = sorted({r.start for r in drops[shop] if r.start >= WEEK})
        sched = schedules[shop] = {
            k: list(batch(reserved if k == "reserved" else times, hold, k))
            for k, hold in CASES.items()
        }
        for k, trigger in LIVE.items():
            sched[k] = automatic(opened, data.end, sched[trigger])
        load.update(cost(opened, data.end, drops[shop], sched))
        per_hour = Counter(t // HOUR for t in times)
        for h in range((opened + HOUR - 1) // HOUR, data.end // HOUR):
            n = per_hour[h]
            hours.append(n)
            if n > high:
                high = n
                peak = cost(h * HOUR, (h + 1) * HOUR, drops[shop], sched)
    hours.sort()
    return {
        "load": load,
        "peak": peak,
        "priceChanges": sum(map(len, ticks.values())),
        "hours": {
            "full": len(hours),
            "nonempty": len(hours) - hours.count(0),
            "p99": hours[(99 * len(hours) - 1) // 100],
            "max": high,
        },
        "eligibility": outcomes(data.rows, audit, keys, locations, schedules, data.end),
    }
