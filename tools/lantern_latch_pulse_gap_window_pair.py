"""Route an authorized local handoff through one intact Resume watch.

No network, route provisioning, or default notifier. The trusted owner must
authenticate the current seller pin and each screen, and serialize revocation
with its own bounded, synchronous, non-reentrant submission callback.
"""

import re

from . import lantern_latch_pulse_gap_window_resume as watch

p, gate = watch.p, watch.gate
ROLES = ("primary", "backup")


def result(status, route=None):
    return {"status": status, "route": route}


def stop(s, pin):
    if ended := watch.terminal(s):
        return result(ended["status"])
    if s["pin"] != pin:
        return result("superseded")
    return None


def choose(s, pin, allowed, ready, cutoff, *, claimed):
    """Re-evaluate local permission and both availability and time under lock."""
    if s["clock"] >= cutoff:
        return result("uncertain" if claimed else "expired"), None
    role = None
    permitted = allowed(pin) is True
    if refused := stop(s, pin):
        return refused, None
    if permitted:
        for candidate in ROLES:
            if s["clock"] >= cutoff:
                break
            available = ready(candidate) is True
            if refused := stop(s, pin):
                return refused, None
            if available:
                role = candidate
                break
    if s["clock"] >= cutoff:
        return result("uncertain" if claimed else "expired"), None
    if role is None:
        reason = "unavailable" if permitted else "denied"
        return result("uncertain" if claimed else reason), None
    return None, role


def deliver(path, quote, *, pin, allowed, ready, emit):
    """Try at most one screen. Caller supplies all authority and transport.

    allowed(pin) validates current permission and the latest seller observation.
    ready(role) checks both authorization and reachability without sending a card.
    emit(role, cards, cutoff) must enforce the exclusive deadline itself and
    return literal True for acceptance. Any ambiguity consumes the entry.
    """
    p.need(type(pin) is str and re.fullmatch("[a-f0-9]{64}", pin))
    p.need(all(callable(f) for f in (allowed, ready, emit)))
    with p.locked(path, watch.ROLE) as s:
        if ended := watch.terminal(s):
            return result(ended["status"])
        if s["pin"] is not None and s["pin"] != pin:
            return result("superseded")
        state = watch.view(s, s["clock"])
        work = state["pending"]
        if not work:
            return result(state["status"])
        p.need(s["pin"] == pin and work["at"] == s["at"])
        gate.check(quote, work["sku"], work["at"], s["clock"])
        if not quote["stock"] or quote["total"] != work["total"]:
            return result("held")
        cutoff = min(
            quote["at"] + gate.WINDOW, min(quote["until"], work["until"]) - watch.MARGIN
        )
        rejected, _ = choose(s, pin, allowed, ready, cutoff, claimed=False)
        if rejected:
            return rejected
        origin = work["origin"]
        p.need(origin > s["claimed"] and work["total"] <= s["cap"])
        s.update(pending=None, claimed=origin, outcome="uncertain")
    # A crash from here onwards can lose the card, never grant a second attempt.
    with p.locked(path, watch.ROLE) as s:
        if rejected := stop(s, pin):
            return rejected
        if s["claimed"] != origin or s["outcome"] != "uncertain":
            return result("superseded")
        cards = ((work["sku"], work["total"], origin),)
        rejected, role = choose(s, pin, allowed, ready, cutoff, claimed=True)
        if rejected:
            return rejected
        if emit(role, cards, cutoff) is True:
            s["outcome"] = "accepted"
        return result(s["outcome"], role)
