"""Upper bound on coverage for one watch with known eligible time intervals."""

from . import lantern_latch_pulse_gap_window_resume as w

csv = w.csv
HEADER = "kind,start_ms,end_ms"
LIMIT = 2 * 1024 * 1024
LEAD = 1000
SPAN = LEAD + w.MARGIN
EXAMPLE = b"""kind,start_ms,end_ms
DEAL,0,10000
DEAL,20000,30000
DEAL,40000,50000
DEAL,60000,70000
DEAL,80000,84630
PRIMARY,0,13000
PRIMARY,40000,45000
PRIMARY,60000,63000
BACKUP,20000,30000
BACKUP,40000,50000
BACKUP,63000,70000
BACKUP,80000,90000
"""


def parse(raw, *, screens_only=False):
    w.need(type(raw) is bytes and len(raw) <= LIMIT)
    groups = {"DEAL": [], "PRIMARY": [], "BACKUP": []}
    if screens_only and raw.decode("utf-8-sig") in (
        HEADER,
        HEADER + "\n",
        HEADER + "\r\n",
    ):
        return groups
    for kind, a, b in csv.table(raw, HEADER, 50000):
        w.need(kind in groups and not (screens_only and kind == "DEAL"))
        start = csv.decimal(a, 0, w.core.WEEK - 1)
        end = csv.decimal(b, start + 1, w.core.WEEK)
        rows = groups[kind]
        if rows:
            prev, until = rows[-1]
            w.need(until <= start)
            if kind != "DEAL" and until == start:
                rows[-1] = (prev, end)
                continue
        rows.append((start, end))
    w.need(screens_only or groups["DEAL"])
    return groups


def earliest(offers, intervals):
    """Earliest continuous slot per opportunity, never joining different screens."""
    i = 0
    for entry, stop in offers:
        end = min(stop, entry + w.HISTORY)
        while i < len(intervals):
            a, b = intervals[i]
            start = max(a, entry)
            if start + SPAN < b:
                yield start if start + SPAN < end else None
                break
            i += 1
        else:
            yield None


def release(items, applied_raw, width, after, through):
    """Seller-side trigger list for (after, through]. Never dispatch a past offer."""
    csv.number(after, 0, w.core.WEEK - 2)
    csv.number(through, after + 1, w.core.WEEK - 1)
    names = list(items)
    scopes = csv.index(items, width)
    events = {}
    for offset, i, before, value in csv.parse_edits(applied_raw, items):
        w.need(offset <= through)
        sku = names[i]
        if offset > after and w.core.crossing(before, value, items[sku]):
            events.setdefault(offset, set()).add(scopes[sku])
    return {
        "mode": "release",
        "sent": False,
        "events": [[stamp, sorted(groups)] for stamp, groups in sorted(events.items())],
    }


def audit(raw):
    groups = parse(raw)
    offers = groups["DEAL"]
    n = len(offers)
    primary = backup = both = to_backup = 0
    for a, b in zip(
        earliest(offers, groups["PRIMARY"]),
        earliest(offers, groups["BACKUP"]),
        strict=True,
    ):
        primary += a is not None
        backup += b is not None
        both += a is not None and b is not None
        to_backup += b is not None and (a is None or b < a)
    union = primary + backup - both
    return {
        "mode": "capacity",
        "sent": False,
        "opportunities": n,
        "primary": primary,
        "backup": backup,
        "both": both,
        "either": union,
        "added": union - primary,
        "unreachable": n - union,
        "too_short": sum(stop - entry <= SPAN for entry, stop in offers),
        "first_primary": union - to_backup,
        "first_backup": to_backup,
        "possible_95": union * 100 >= 95 * n,
    }
