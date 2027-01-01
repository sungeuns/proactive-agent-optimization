"""Local five-week replay. Decide from past weeks before scoring the last week."""

from bisect import bisect_left

from . import lantern_latch_pulse_gap_compare as trial

p, gap, journal, need = trial.p, trial.gap, trial.journal, trial.need
DAY, WEEK = trial.DAY, trial.WEEK
WINDOWS = (0, 15, 60, 120)
BASES = ("hourly", "three")
ARMS = (*BASES, *(f"m{m}" for m in WINDOWS))
REASONS = ("empty", "timing", "missed", "volume", "pilot")
GRIDS = {
    name: (*range(1800, WEEK, stride), WEEK)
    for name, stride in zip(BASES, (3600, 10800), strict=True)
}
FIELDS = (
    "requests",
    "sent",
    "operations",
    "within3h",
    "late",
    "missed",
    "paired_hourly",
    "paired_three",
    "skipped",
)


def schedule(drops, window, delay, limit=14):
    """Start a public timer on *any* drop. Match private entries at delivery."""
    deadline = sent = skipped = last = 0
    visits = []
    first = True
    for t, match in drops:
        need(0 < t <= WEEK and last <= t)
        last = t
        if t > deadline:
            deadline = min(t + window * 60, WEEK)
            sent += 1
            first = True
        if first and match:
            first = False
            arrival = deadline + delay
            if arrival < WEEK:
                if len(visits) < limit:
                    visits.append(arrival)
                else:
                    skipped += 1
    visits.append(WEEK)
    return visits, sent, skipped


def outcome(start, end, visits):
    at = visits[bisect_left(visits, start)]
    if at >= end:
        return "missed"
    return "within3h" if at - start <= 10800 else "late"


def week(drops, intervals, delay, limit=14):
    """Episode identity is retained by comparing both schedules on the same interval."""
    need(type(delay) is int and 0 <= delay <= DAY)
    need(type(limit) is int and limit in (14, 28, 56))
    need(sum(hit for _, hit in drops) == len(intervals))
    arms = {}
    for name in ARMS:
        if name in GRIDS:
            visits, sent, skipped = GRIDS[name], 0, 0
        else:
            visits, sent, skipped = schedule(drops, int(name[1:]), delay, limit)
        row = arms[name] = dict.fromkeys(FIELDS, 0)
        row.update(
            requests=len(visits),
            sent=sent,
            operations=len(visits) + sent,
            skipped=skipped,
        )
        for start, end in intervals:
            status = outcome(start, end, visits)
            row[status] += 1
            if status == "within3h":
                for base in BASES:
                    row["paired_" + base] += (
                        outcome(start, end, GRIDS[base]) == "within3h"
                    )
    return {"episodes": len(intervals), "signals": len(drops), "arms": arms}


def combine(weeks):
    return {
        "episodes": sum(w["episodes"] for w in weeks),
        "signals": sum(w["signals"] for w in weeks),
        "arms": {
            name: {
                field: sum(w["arms"][name][field] for w in weeks) for field in FIELDS
            }
            for name in ARMS
        },
    }


def reason(summary, mode="m60"):
    arms = summary["arms"]
    hourly, three, batch = arms["hourly"], arms["three"], arms[mode]
    if not hourly["within3h"]:
        return "empty"
    if 100 * batch["paired_hourly"] < 95 * hourly["within3h"]:
        return "timing"
    if batch["missed"] > hourly["missed"]:
        return "missed"
    if batch["operations"] >= three["operations"]:
        return "volume"
    return "pilot"


def option(prior):
    """A separate pilot if the seller can test a different publication time."""
    if not prior["arms"]["hourly"]["within3h"]:
        return "three"
    candidates = []
    for window in WINDOWS:
        key = f"m{window}"
        if reason(prior, key) == "pilot":
            row = prior["arms"][key]
            candidates.append(
                (row["operations"], -row["paired_hourly"], row["missed"], window, key)
            )
    return min(candidates)[-1] if candidates else "hourly"


def decide(training):
    need(len(training) == 4)
    prior = combine(training)
    why = reason(prior)
    selected = "m60" if why == "pilot" else "hourly"
    return {
        "training": prior,
        "option": option(prior),
        "reason": why,
        "selected": selected,
        "quiet_alternative": "three" if why == "empty" else selected,
    }


def changes(raw, start):
    """Read only the bytes already validated against both boundary files."""
    rows = journal._lines(raw)
    next(rows)
    for line in rows:
        _, stamp, sku, before, after = line.decode("ascii").split(",")
        t = p.importer.timestamp(stamp) // 1000 - start
        yield t, sku, journal._amount(before), journal._amount(after)


def periods(events, caps, delay, limit=14):
    # A crossing at midnight on the last day is credited to the closing
    # interval. A continuing opportunity never reopens in the next week.
    iterator = iter(events)
    item = next(iterator, None)
    for n in range(5):
        offset = n * WEEK
        drops, spans, active = [], [], {}
        while item and item[0] <= offset + WEEK:
            stamp, sku, old, new = item
            t = stamp - offset
            cap = caps.get(sku, 0)
            crossing = old > cap >= new
            if old > new:
                drops.append((t, crossing))
            if crossing:
                active[sku] = t
            elif new > cap and sku in active:
                spans.append((active.pop(sku), t))
            item = next(iterator, None)
        spans.extend((t, WEEK + 1) for t in active.values())
        yield week(drops, spans, delay, limit)
    need(item is None)


def fit(count, opening, raw, closing, caps, delay=0, limit=14):
    """Evaluate a fixed public service on one device. Return counts only."""
    p.totals(caps)
    doc, _ = gap._unpack(journal.build("fit", 1, count, opening, raw, closing))
    need(caps.keys() <= doc["prices"].keys())
    start, stop = doc["first"][1] // 1000, doc["last"][1] // 1000
    need((start + 9 * 3600) % DAY == 0 and stop - start == 5 * WEEK)
    weeks = periods(changes(raw, start), caps, delay, limit)
    selection = decide([next(weeks) for _ in range(4)])
    test = next(weeks)
    need(next(weeks, None) is None)
    return {
        "status": "fit",
        "v": 1,
        "delay_seconds": delay,
        "limit": limit,
        **selection,
        "evaluation": test,
        "observed_reason": reason(test),
        "scheduled": False,
        "sent": False,
        "may_display": False,
    }
