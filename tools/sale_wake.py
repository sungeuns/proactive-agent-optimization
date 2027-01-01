"""Place bounded read attempts inside a sale and the user's permission window."""

from datetime import timedelta

from .sale_times import iso, parse_time, require


def schedule(start, end, now, expires, *, lead=60, reserve=2, checks=2):
    """Return review times, never notification times. Bounds and output are UTC seconds."""
    require(type(checks) is int and 1 <= checks <= 3)
    require(type(lead) is int and 1 <= lead <= 604800)
    require(type(reserve) is int and 1 <= reserve <= 3600)
    require(all(type(x) is str and "." not in x for x in (start, end, now, expires)))
    opening, closing, current, expiry = map(parse_time, (start, end, now, expires))
    require(closing > opening)
    stop = min(closing, expiry)
    first = max(opening, current)
    finish = stop - timedelta(seconds=lead)
    last = finish - timedelta(seconds=reserve)
    slots = []
    if first <= last:
        slots.append(first)
        if checks == 3:
            slots.append(
                first + timedelta(seconds=int((last - first).total_seconds()) // 2)
            )
        if checks >= 2:
            slots.append(last)
    return {
        "review_at": [iso(t) for t in sorted(set(slots))],
        "display_before": iso(finish),
        "lead_seconds": lead,
        "reserve_seconds": reserve,
        "needs_live_check": True,
    }
