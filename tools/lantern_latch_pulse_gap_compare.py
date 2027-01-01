"""Replay five local weeks privately. No receipt, device mutation, or real signals."""

from bisect import bisect_left

from . import lantern_latch_pulse_gap_rhythm as rhythm

p, gap, journal, need = rhythm.p, rhythm.gap, rhythm.journal, rhythm.need
DAY = rhythm.DAY
WEEK = 7 * DAY


def _trigger(crossings, delay, extra):
    # The first arrival each day costs one ordinary check. Later distinct
    # seconds can spend a shared weekly allowance. A stale signal still costs.
    days = [[] for _ in range(7)]
    for start in crossings:
        arrived = start + delay
        if arrived >= WEEK:
            break
        slots = days[arrived // DAY]
        if not slots:
            slots.append(arrived)
        elif extra and slots[-1] != arrived:
            extra -= 1
            slots.append(arrived)
    ticks = []
    for day, times in enumerate(days):
        ticks.extend(times or [(day + 1) * DAY - 1])
    return ticks + [WEEK]


def _weekly(starts, delay, wait):
    visits = []
    for start in starts:
        at = start + delay
        if visits and at <= visits[-1]:
            continue
        if len(visits) == 14 or at + wait >= WEEK:
            break
        visits.append(at + wait)
    return visits + [WEEK]


def _score(intervals, visits):
    result = {"requests": len(visits), "within3h": 0, "late": 0, "missed": 0}
    for start, end in intervals:
        at = visits[bisect_left(visits, start)]
        if at >= end:
            result["missed"] += 1
        elif at - start <= 10800:
            result["within3h"] += 1
        else:
            result["late"] += 1
    return result


def compare(count, opening, raw, closing, caps, delay=0, wait=0, bundle=3600):
    """Use only the first four weeks to choose a clock, then evaluate the fifth."""
    need(type(delay) is int and 0 <= delay <= DAY)
    need(type(wait) is int and 0 <= wait <= DAY)
    need(type(bundle) is int and 0 <= bundle <= DAY)
    p.totals(caps)
    doc, _ = gap._unpack(journal.build("trial", 1, count, opening, raw, closing))
    need(caps.keys() <= doc["prices"].keys())
    start, stop = doc["first"][1] // 1000, doc["last"][1] // 1000
    need((start + 9 * 3600) % DAY == 0 and stop - start == 35 * DAY)
    split = stop - WEEK
    training, starts, intervals, active = [], [], [], {}
    signals = batches = release = 0
    packets = []
    rows = journal._lines(raw)
    next(rows)
    for line in rows:
        _, stamp, sku, a, b = line.decode("ascii").split(",")
        old, new = journal._amount(a), journal._amount(b)
        t = p.importer.timestamp(stamp) // 1000 - split
        if t <= 0:
            if old > new:
                training.append(t % DAY)
            continue
        # Seller windows start with any drop, before the private budget filter.
        if old > new:
            signals += 1
            if t > release:
                batches += 1
                release = min(WEEK, t + bundle)
        if sku not in caps:
            continue
        if old > caps[sku] >= new:
            active[sku] = t
            starts.append(t)
            if (
                len(packets) < 14
                and release + delay < WEEK
                and (not packets or packets[-1] != release + delay)
            ):
                packets.append(release + delay)
        elif new > caps[sku] and sku in active:
            intervals.append((active.pop(sku), t))
    intervals.extend((t, WEEK + 1) for t in active.values())
    first = rhythm.choose(training, 1)[0]
    schedules = {
        "fixed": [*range(10 * 3600 + 1800, WEEK, DAY), WEEK],
        "public": [*range(first, WEEK, DAY), WEEK],
        "hourly": [*range(1800, WEEK, 3600), WEEK],
        "trigger": _trigger(starts, delay, 0),
        "reserve": _trigger(starts, delay, 7),
        "weekly": _weekly(starts, delay, wait),
        "packet": [*packets, WEEK],
    }
    return {
        "status": "compare",
        "episodes": len(intervals),
        "signals": signals,
        "delay_seconds": delay,
        "weekly_wait_seconds": wait,
        "seller_bundle_seconds": bundle,
        "seller_batches": batches,
        "daily_kst": f"{first // 3600:02d}:30",
        "arms": {key: _score(intervals, times) for key, times in schedules.items()},
        "sent": False,
        "may_display": False,
        "scheduled": False,
    }


def example():
    """Example includes a short return, two coincident drops and an unwatched SKU."""

    def sheet(date):
        return (
            "id,price,shipping,availability,observed_at\n"
            + "".join(
                f"{sku},102000 KRW,KR:::0 KRW,in_stock,2025-{date}T00:00:00+09:00\n"
                for sku in ("BAG", "BOOK", "TEA")
            )
        ).encode()

    spans = [
        *((f"01-{day:02}", "BOOK", "08:00", "09:00") for day in (2, 9, 16, 23)),
        ("01-29", "BOOK", "08:00", "08:45"),
        ("01-29", "BAG", "08:00", "11:30"),
        ("01-29", "BOOK", "18:00", "18:20"),
        ("01-30", "TEA", "07:00", "20:00"),
        ("02-01", "BAG", "10:25", "11:10"),
        ("02-03", "BOOK", "14:00", "21:00"),
    ]
    edits = []
    for date, sku, begin, end in spans:
        for time, a, b in ((begin, 102000, 99000), (end, 99000, 102000)):
            edits.append(f"2025-{date}T{time}:00+09:00,{sku},{a} KRW,{b} KRW\n")
    raw = (
        journal.HEADER
        + b"\n"
        + "".join(f"{i},{v}" for i, v in enumerate(sorted(edits), 1)).encode()
    )
    return (
        len(edits),
        sheet("01-01"),
        raw,
        sheet("02-05"),
        {"BOOK": 100000, "BAG": 100000},
    )
