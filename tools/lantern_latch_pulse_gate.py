"""Guest-cart handoff for a trusted single host, with no built-in delivery channel.

The host authenticates the shop, deadline and fresh quotes, verifies consent,
and implements a bounded local emitter. Never pass seller-provided instructions
as a callback. Acceptance describes a transport call, not attention.
"""

from . import lantern_latch_pulse as p

f, need = p.f, p.need
WINDOW = 1600
MARGIN = 700


def check(quote, sku, observed, now):
    f.fields(quote, "at end sku stock unit fee total quantity currency until")
    need(quote["sku"] == sku and quote["currency"] == "KRW")
    need(type(quote["stock"]) is bool and type(quote["quantity"]) is int)
    for k in ("at", "end", "until"):
        need(type(quote[k]) is int)
    need(0 < observed <= quote["at"] <= quote["end"] <= now and quote["until"] > 0)
    f.positive(quote["unit"])
    if quote["stock"]:
        fee = quote["fee"]
        f.positive(quote["total"])
        need(type(fee) is int and fee >= 0 and quote["quantity"] == 1)
        need(quote["unit"] + fee == quote["total"])
    else:
        need(quote["quantity"] == 0 and quote["fee"] is None and quote["total"] is None)


def reply(seq, status, cards=None):
    return {"through": seq, "status": status, "cards": cards or []}


def select(s, request, allowed):
    seq = s["head"][0]
    if s.get("closed"):
        return reply(seq, "withdrawn"), None
    f.fields(request, "series through deadline carts")
    f.positive(request["through"])
    need(request["series"] == s["series"] and request["through"] == seq)
    if not s["pending"]:
        return reply(seq, "empty"), None
    if allowed() is not True:
        return reply(seq, "denied"), None
    carts = request["carts"]
    need(type(carts) is dict and carts.keys() <= s["prices"].keys())
    deadline = request["deadline"]
    observed = s["head"][1]
    need(type(deadline) is int and deadline > observed)
    now = f.now()
    if now + MARGIN >= deadline:
        return reply(seq, "expired"), None
    fresh = deadline - MARGIN
    cards = []
    stale = False
    for sku, work in sorted(s["pending"].items()):
        if sku not in carts:
            continue
        quote = carts[sku]
        check(quote, sku, observed, now)
        if now >= quote["at"] + WINDOW or now + MARGIN >= quote["until"]:
            stale = True
            continue
        if not quote["stock"] or quote["total"] != work["total"]:
            continue
        need(work["through"] == seq and 1 < work["origin"] <= seq)
        need(work["total"] == s["prices"][sku] <= s["caps"][sku])
        cards.append([sku, work["total"], work["origin"]])
        fresh = min(fresh, quote["at"] + WINDOW, quote["until"] - MARGIN)
    if not cards:
        return reply(seq, "stale" if stale else "held"), None
    return reply(seq, "uncertain", cards), (now, fresh)


def deliver(device, request, emit, *, allowed):
    """Only validated items are consumed. Serialize a single bounded call with withdrawal."""
    need(callable(allowed) and callable(emit))
    with p.locked(device, "agent") as s:
        result, window = select(s, request, allowed)
        if window is None:
            return result
        seq = result["through"]
        for sku, _, _ in result["cards"]:
            del s["pending"][sku]
        # Commit the claim first. An abrupt exit can lose a display but cannot
        # automatically resend a notification already accepted by the server.
        claims = {
            sku: [seq, total, origin, "uncertain"]
            for sku, total, origin in result["cards"]
        }
        s.setdefault("handoffs", {}).update(claims)
    with p.locked(device, "agent") as s:
        if s.get("closed"):
            return reply(s["head"][0], "withdrawn")
        if s["head"][0] != seq or any(
            s.get("handoffs", {}).get(k) != v for k, v in claims.items()
        ):
            return reply(seq, "superseded")
        lower, upper = window
        if allowed() is True and lower <= f.now() < upper:
            items = tuple((k, total) for k, total, _ in result["cards"])
            if emit(items, upper) is True:
                for sku in claims:
                    s["handoffs"][sku][-1] = "accepted"
                result["status"] = "accepted"
        return result
