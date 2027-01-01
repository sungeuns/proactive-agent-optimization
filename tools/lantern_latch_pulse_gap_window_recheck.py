"""Local scheduling for a single Resume group. The notice never authorizes a card.

The host authenticates notice and observation digests separately and supplies
a stable timestamp for each real return. Use a single trusted private DB and
serialize feed changes and withdrawal with the host's actual dispatch.
"""

from . import lantern_latch_pulse_gap_window_pair as pair

w, p = pair.watch, pair.p
need = p.need
LEAD = 1000 + w.MARGIN
KIND = "recheck-1"


def status(name):
    return {"status": name}


def notice(series, epoch, items, applied_raw, width, scope, at, firm, sale):
    """One canonical, complete public notice per group and applied millisecond."""
    meta, group = w.binding(series, epoch, items, width, scope)
    w.deadlines(epoch, at, firm, sale)
    members = {sku for sku, _, _ in group}
    names = list(items)
    affected = []
    for offset, i, before, after in w.csv.parse_edits(applied_raw, items):
        when = epoch + offset
        need(when <= at)
        sku = names[i]
        if when == at and sku in members and w.core.crossing(before, after, items[sku]):
            affected.append(sku)
    need(affected)
    return p.encode(
        dict(meta, kind=KIND, applied=at, firm=firm, sale=sale, items=sorted(affected))
    )


def validate(doc, s):
    meta = s["meta"]
    need(
        type(doc) is dict
        and set(doc) == set(meta) | {"kind", "applied", "firm", "sale", "items"}
    )
    need(p.encode({k: doc[k] for k in meta}) == p.encode(meta) and doc["kind"] == KIND)
    at = doc["applied"]
    w.deadlines(meta["epoch"], at, doc["firm"], doc["sale"])
    names = doc["items"]
    need(type(names) is list and 0 < len(names) <= len(s["group"]))
    members = {sku for sku, _, _ in s["group"]}
    need(all(type(name) is str and name in members for name in names))
    need(names == sorted(set(names)))
    return at


def remember(path, raw, expected, *, unavailable):
    """Apply the public trigger regardless of any match to the private cap."""
    need(type(unavailable) is bool and type(expected) is str)
    doc = p.parse(raw)
    need(raw == p.encode(doc) and p.digest(doc) == expected)
    with p.locked(path, w.ROLE) as s:
        if ended := w.terminal(s):
            return status(ended["status"])
        at = validate(doc, s)
        if ended := w.terminal(s):
            return status(ended["status"])
        now = s["clock"]
        state = s.setdefault(
            "recheck", {"at": 0, "pin": None, "event": 0, "until": 0, "issued": None}
        )
        need(state["at"] <= at <= now)
        if state["at"] == at:
            need(state["pin"] == expected)
            return status("replay")
        state.update(at=at, pin=expected)
        until = min(s["stop"], doc["sale"], at + w.HISTORY)
        if (
            at <= s["start"]
            or s["sku"] not in doc["items"]
            or until <= now
            or (not unavailable and now + LEAD < min(doc["firm"], doc["sale"]))
        ):
            return status("skipped")
        state.update(event=at, until=until)
        return status("remembered")


def request(path, returned_at, *, allowed, ready):
    """Reserve one local read per trusted transition. No external work here."""
    need(callable(allowed) and callable(ready))
    with p.locked(path, w.ROLE) as s:
        if ended := w.terminal(s):
            return status(ended["status"])
        w.instant(returned_at, s["start"], s["clock"])
        state = s.get("recheck")
        if not state or not state["event"] or returned_at <= state["event"]:
            return status("idle")
        previous = state["issued"]
        if previous and returned_at <= previous["returned_at"]:
            return status("consumed")
        until = state["until"]
        if s["clock"] + LEAD >= until:
            return status("late")
        permitted = allowed() is True
        if ended := w.terminal(s):
            return status(ended["status"])
        if not permitted:
            return status("denied")
        for role in pair.ROLES:
            if s["clock"] + LEAD >= until:
                return status("late")
            available = ready(role) is True
            if ended := w.terminal(s):
                return status(ended["status"])
            if s["clock"] + LEAD >= until:
                return status("late")
            if available:
                ticket = {
                    "status": "refresh",
                    "scope": s["meta"]["scope"],
                    "returned_at": returned_at,
                    "until": until,
                }
                state["issued"] = ticket
                return ticket
        return status("unavailable")


def deliver(path, ticket, quote, *, pin, allowed, ready, emit):
    """The host supplies a separately pinned new observation and current cart.

    Keep authority checks at the actual submission. Do not call back into this
    watch from a callback. Only a trusted host can serialize its own external
    permission and seller updates with its bounded synchronous submission.
    """
    need(type(ticket) is dict and ticket.get("status") == "refresh")
    need(type(pin) is str)
    with p.locked(path, w.ROLE) as s:
        if ended := w.terminal(s):
            return pair.result(ended["status"])
        state = s.get("recheck")
        if not state or p.encode(state["issued"]) != p.encode(ticket):
            return pair.result("superseded")
        if (
            state["event"] >= ticket["returned_at"]
            or pin != s["pin"]
            or s["at"] < ticket["returned_at"]
        ):
            return pair.result("superseded")
        if s["clock"] + w.MARGIN >= ticket["until"]:
            return pair.result("expired")
        pair.gate.check(quote, s["sku"], s["at"], s["clock"])
        bounded = dict(quote, until=min(quote["until"], ticket["until"]))
    return pair.deliver(path, bounded, pin=pin, allowed=allowed, ready=ready, emit=emit)
