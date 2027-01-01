"""Find a missed entry to request from the original journal. No display authority."""

from bisect import bisect_right

if __package__:
    from . import lantern_latch_resume as resume
else:
    import lantern_latch_resume as resume

f = resume.f


def candidate(doc, baseline, code, cap, current):
    """Return the latest new eligible revision after the last processed state."""
    f.fields(baseline, f.HEAD)
    f.fields(current, f.HEAD)
    f.need(f.identity(doc) == f.identity(baseline) == f.identity(current))
    f.positive(cap)
    starts = resume.validate(doc)
    start = baseline["seq"]
    f.need(doc["first"] <= start <= doc["seq"] == current["seq"])
    peak = doc["peaks"][bisect_right(starts, f.number(code)) - 1][2]
    if peak[-1][1] > cap:
        return None
    return next((n + 1 for n, p in reversed(peak) if n >= start and p > cap), None)
