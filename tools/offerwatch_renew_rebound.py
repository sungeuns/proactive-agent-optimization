"""A single watched SKU. Feed availability can veto a quote but never authorize it."""

ARMS = ("html", "offers", "text", "property", "queued", "gate", "poll", "watch")
STEPS = "ABCDE"
STATES = ("idle", "ready", "spent")


def need(ok):
    if not ok:
        raise ValueError("unverified observation")


def next_action(arm, step, state, available, consent):
    need(arm in ARMS and step in tuple(STEPS) and state in STATES)
    need(type(available) is bool and type(consent) is bool)
    if not consent or state == "spent":
        return "spent", False
    if arm == "poll":
        return state, step in "CDE"
    if arm == "watch":
        if not available:
            return "idle", False
        return state, step in "CDE" and state == "idle"
    if not available:
        return ("spent" if state == "ready" else state), False
    if arm in ("queued", "gate"):
        return state, step == ("B" if arm == "queued" else "C")
    return state, state == "idle"


def observed(arm, ok):
    need(arm in ARMS and type(ok) is bool)
    return "ready" if ok else ("idle" if arm in ("watch", "poll") else "spent")


def visible(step, state):
    need(step in tuple(STEPS) and state in STATES)
    return step in "CDE" and state == "ready"
