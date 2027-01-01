"""Offline policy example for one watch. Inputs are relative observation indices."""


def reserve(period, phase, horizon, lead, today, last_check, used, notice):
    """Return the due slot, whether to check now, and the remaining on-time fallback."""
    if not (
        all(
            type(i) is int
            for i in (period, phase, horizon, lead, today, last_check, used)
        )
        and 1 <= phase <= period <= 1000000
        and 0 <= lead < period
        and 0 <= used <= last_check <= today <= horizon <= 1000000
        and today > 0
        and (used == 0 or used < last_check)
    ):
        raise ValueError("Invalid schedule")
    fresh = False
    if notice is not None:
        if not (
            type(notice) in (list, tuple)
            and len(notice) == 2
            and all(type(v) is int for v in notice)
            and 0 < notice[0] < notice[1] <= today
        ):
            raise ValueError("Invalid notice")
        stamp, issue = notice
        fresh = today - issue <= 2 and stamp > used
    # Each scheduled slot has a disjoint interval. It cannot be borrowed twice.
    due = phase + ((today + period - 1 - phase) // period) * period
    if due > horizon:
        return {"slot": None, "action": "end", "next": None}
    consumed = last_check > max(0, due - period)
    action = "wait"
    if not consumed:
        if today == due:
            action = "planned"
        elif fresh and due - today <= lead:
            action = "early"
    following = due + period if consumed or action != "wait" else due
    return {
        "slot": due,
        "action": action,
        "next": following if following <= horizon else None,
    }
