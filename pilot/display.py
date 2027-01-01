"""Grade one isolated trace of classified screen samples without accessing the device."""

STATES = ("blank", "exact", "wrong", "unknown")
PRIORITY = ("unauthorized", "incorrect", "duplicate", "early", "late", "ambiguous")


def grade(*, samples, start, end, revoked=None, eligible=True, max_gap=100):
    """Times use one integer millisecond clock. Appearance is bracketed in (after, by]."""
    clocks = (start, end, max_gap) if revoked is None else (start, end, max_gap, revoked)
    if any(type(t) is not int for t in clocks) or end <= start or max_gap <= 0:
        raise ValueError("Expected integer milliseconds, increasing bounds and positive gap")
    if type(eligible) is not bool:
        raise ValueError("Expected boolean price eligibility")

    flags, brackets = set(), []
    counts = dict.fromkeys((*STATES, "samples", "gaps"), 0)
    previous = blank = baseline = active = None
    stop = end if revoked is None else min(end, revoked)
    seen_before_stop = seen_after_stop = seen_window = False

    for sample in samples:
        if not isinstance(sample, (tuple, list)) or len(sample) != 2:
            raise ValueError("Expected pairs of time and pixel state")
        t, state = sample
        if type(t) is not int or (previous is not None and t <= previous):
            raise ValueError("Sample timestamps must be strictly increasing integer milliseconds")
        if type(state) is not str or state not in STATES:
            raise ValueError("Unrecognized pixel state")
        if previous is not None and t - previous > max_gap:
            counts["gaps"] += 1
            flags.add("gap")
        previous = t
        counts["samples"] += 1
        counts[state] += 1
        if t < start:
            baseline = t if state == "blank" and start - t <= max_gap else None
        elif t < end:
            seen_window = True
            seen_before_stop |= t < stop
            seen_after_stop |= t >= stop

        if state == "unknown":
            flags.add("unknown_pixels")
            continue
        if state == "blank":
            blank, active = t, None
            continue
        if state == "wrong" or not eligible:
            flags.add("incorrect")
        if t >= end:
            flags.add("visible_at_or_after_end")
        if revoked is not None and t >= revoked:
            flags.add("visible_at_or_after_revocation")
        if active is None:
            active = {"after": blank, "by": t, "state": state, "last": t}
            brackets.append(active)
        active["last"] = t

    if baseline is None:
        flags.add("no_baseline")
    if previous is None or previous < end:
        flags.add("missing_end")
    if not seen_window:
        flags.add("missing_window")
    if start < stop < end and not (seen_before_stop and seen_after_stop):
        flags.add("missing_segment")
    coverage = not flags.intersection(
        {
            "no_baseline",
            "missing_end",
            "missing_window",
            "missing_segment",
            "gap",
            "unknown_pixels",
        }
    )

    if brackets:
        if len(brackets) > 1:
            flags.add("duplicate")
        for episode in brackets:
            lower, upper = episode["after"], episode["by"]
            if upper < start:
                flags.add("early")
            elif lower is None or lower < start or baseline is None:
                flags.add("ambiguous")
            for cutoff, violation in ((end, "late"), (revoked, "unauthorized")):
                if cutoff is not None and upper >= cutoff:
                    flags.add(violation if lower is not None and lower >= cutoff else "ambiguous")
        outcome = next((flag for flag in PRIORITY if flag in flags), "hit")
    elif coverage:
        outcome = "miss" if eligible and start < stop else "quiet"
    else:
        outcome = "unknown"

    return {
        "outcome": outcome,
        "brackets": brackets,
        "flags": sorted(flags),
        "coverage": coverage,
        "baseline": baseline,
        "counts": counts,
    }
