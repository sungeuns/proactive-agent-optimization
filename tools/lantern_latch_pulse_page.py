"""Offer a single bounded page on demand, leaving overflow on the device."""

from . import lantern_latch_pulse_gate as gate


def cursor(device):
    """Recover the last reserved view after a restart. Does not grant permission."""
    with gate.p.locked(device, "agent") as state:
        seq = state["head"][0]
        if state.get("closed"):
            return {"through": seq, "reserved": None}
        revision, last = state.get("page", (seq, 0))
        return {"through": seq, "reserved": last if revision == seq else 0}


def deliver_page(device, request, emit, *, allowed, page=1, capacity=2):
    """Use fresh quotes on every invocation. The host decides when to request a page.

    Sort by earliest end, then by product ID. Never dispatch a chain of alerts.
    The final claim rechecks consent, price, sequence and time under the lock.
    """
    gate.f.positive(page)
    gate.need(type(capacity) is int and 1 <= capacity <= 2000)
    gate.need(callable(allowed) and callable(emit))
    with gate.p.locked(device, "agent") as state:
        decision, window = gate.select(state, request, allowed)
        if window is None:
            return decision
        seq = decision["through"]
        revision, last = state.get("page", (seq, 0))
        if revision != seq:
            last = 0
        if page <= last:
            return gate.reply(seq, "replayed")
        gate.need(page == last + 1)
        quotes = request["carts"]

        def priority(sku):
            return min(request["deadline"], quotes[sku]["until"]), sku

        ids = sorted((c[0] for c in decision["cards"]), key=priority)
        selected = {k: dict(quotes[k]) for k in ids[:capacity]}
        batch = request | {"carts": selected}
        # Reserve this one view before release. An interrupted attempt can
        # consume a view number, without auto-opening the next page on retry.
        state["page"] = [seq, page]
    return gate.deliver(device, batch, emit, allowed=allowed)
