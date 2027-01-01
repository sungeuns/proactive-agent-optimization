"""Replay public ranges of delivered totals. No subscription or sale is created."""

from . import lantern_latch_pulse_gap_fit as fit

need, WEEK = fit.need, fit.WEEK
# The range (low, high) contains every integer threshold between the endpoints.
# Each signal arm charges both an outbound packet and a current catalog read.
SETTINGS = {
    "previous": (60, 0, 14),
    "instant": (0, 600, 56),
    "hour": (60, 600, 56),
    "long": (170, 600, 56),
    "limited": (170, 600, 14),
    "late": (170, 3600, 56),
}
FIELDS = (*fit.FIELDS, "frames")


def intersects(old, new, low, high):
    """A downward crossing exists exactly when [new, old) meets [low, high]."""
    return new < old and old > low and new <= high


def range_pct(anchor, shallow, deep):
    """Round both delivered totals down. All integer totals in between count."""
    need(all(type(k) is int for k in (anchor, shallow, deep)))
    need(anchor > 0 and 0 <= shallow <= deep < 100)
    low, high = (anchor * (100 - p) // 100 for p in (deep, shallow))
    need(low > 0)
    return low, high


def publish(drops, bounds):
    # Public merchant inputs only, no watch list or private amount.
    return [(t, i, b, a) for t, i, b, a in drops if intersects(b, a, *bounds[i])]


def pairs(events, caps):
    return [(t, b > caps[i] >= a) for t, i, b, a in events]


def episodes(events, caps):
    spans, active = [], {}
    for t, i, b, a in events:
        if b > caps[i] >= a:
            active[i] = t
        elif a > caps[i] and i in active:
            spans.append((active.pop(i), t))
    spans.extend((t, WEEK + 1) for t in active.values())
    return spans


def grade(spans, visits):
    yes, seen = set(), 0
    for i, (start, end) in enumerate(spans):
        flag = fit.outcome(start, end, visits)
        if flag == "within3h":
            yes.add(i)
        seen += flag != "missed"
    return yes, seen


def result(spans, visits, hits, sent=0, skipped=0, frames=0):
    yes, seen = grade(spans, visits)
    return {
        "requests": len(visits),
        "sent": sent,
        "frames": frames,
        "operations": len(visits) + sent,
        "within3h": len(yes),
        "late": seen - len(yes),
        "missed": len(spans) - seen,
        "paired_hourly": len(yes & hits["hourly"]),
        "paired_three": len(yes & hits["three"]),
        "skipped": skipped,
    }


def compare(events, caps, channels):
    """Input covers one complete week in (0, WEEK]. Zero means not watched."""
    spans = episodes(events, caps)
    hits = {k: grade(spans, v)[0] for k, v in fit.GRIDS.items()}
    arms = {k: result(spans, v, hits) for k, v in fit.GRIDS.items()}
    for channel, drops in channels.items():
        marked = pairs(drops, caps)
        need(sum(entered for _, entered in marked) == len(spans))
        for name, (wait, delay, limit) in SETTINGS.items():
            if name == "previous" and channel != "full":
                continue
            visits, sent, skipped = fit.schedule(marked, wait, delay, limit)
            arms[channel + "_" + name] = result(
                spans, visits, hits, sent, skipped, len(drops)
            )
    return len(spans), arms
