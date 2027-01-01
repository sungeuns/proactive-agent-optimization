"""Evaluate daily polling hours on prior price changes. No host actions or network."""

from datetime import datetime, timedelta, timezone

from . import lantern_latch_pulse_gap_events as journal

p, gap, need = journal.p, journal.gap, journal.need
DAY = 86400
WINDOW = 28 * DAY
KST = timezone(timedelta(hours=9))
COUNTS = (1, 2, 4)


def _rank(samples, k):
    """Exhaust all half-hour phases for k equally spaced daily checks."""
    need(type(k) is int and k in COUNTS)
    stride = DAY // k
    mid = (12 // k) * 3600 + 1800
    history = []
    for second in samples:
        need(type(second) is int and second >= 0 and len(history) < journal.MAX_ROWS)
        history.append(second % stride)
    best = None
    for phase in range(1800, stride, 3600):
        hits = lag_sum = 0
        for when in history:
            lag = (phase - when) % stride
            hits += lag <= 10800
            lag_sum += lag
        key = (-hits, lag_sum, abs(phase - mid), phase)
        if best is None or key < best:
            best = key
    score, _, _, phase = best
    return tuple(range(phase, DAY, stride)), len(history), -score


def choose(samples, k):
    """Local seconds from midnight. Each historical drop counts once."""
    return _rank(samples, k)[0]


def _drops(raw, after, caps):
    # Only called on the identical bytes already checked by the event issuer.
    rows = journal._lines(raw)
    next(rows)
    for line in rows:
        _, stamp, sku, old, new = line.decode("ascii").split(",")
        old, new = journal._amount(old), journal._amount(new)
        if new >= old or (caps is not None and not new <= caps.get(sku, 0) < old):
            continue
        at = p.importer.timestamp(stamp) // 1000
        if at > after:
            yield (at + 9 * 3600) % DAY


def hours(k, count, opening, raw, closing, caps=None):
    """Backtest timing suggestions locally, keeping budgets off the public profile."""
    need(type(k) is int and k in COUNTS)
    summary = journal.build("hours", 1, count, opening, raw, closing)
    doc, _ = gap._unpack(summary)
    if caps is not None:
        p.totals(caps)
        need(caps.keys() <= doc["prices"].keys())
    start, stop = doc["first"][1] // 1000, doc["last"][1] // 1000
    after = max(start, stop - WINDOW)
    times, n, hit = _rank(_drops(raw, after, caps), k)
    return {
        "status": "hours",
        "basis": "catalog_drops" if caps is None else "private_crossings",
        "through": datetime.fromtimestamp(stop, KST).isoformat(),
        "history_seconds": stop - after,
        "samples": n,
        "past_within_3h": hit,
        "fallback": not n,
        "daily_kst": [f"{t // 3600:02d}:30" for t in times],
        "scheduled": False,
        "sent": False,
        "may_display": False,
    }
