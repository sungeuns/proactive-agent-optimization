"""Synchronous adapter for one wake. Only the local integration can supply a fresh checkout."""

from tools import offerwatch_catch_beacon as b

STRATEGIES = ("cached", "retry", "head", "origin")


def terms(offer):
    b.validate(offer)
    return {k: v for k, v in offer.items() if k != "revision"}


def prepare(path, vendor, cached=None, mode="head", *, clock=b.now):
    """Each vendor method must read the seller independently from the supplied cache."""
    b.need(mode in STRATEGIES)
    status = b.device(path, "status", clock=clock)
    if status["status"] != "watching" or "retire" in status:
        return status
    if status["pending"]:
        current = b.device(path, "guard", b.envelope(vendor.head()), clock=clock)
        if current["status"] == "current":
            return {"status": "pending"}
        return current
    if mode in ("cached", "retry"):
        test = b.device(path, "preview", cached, clock=clock)
        if test["status"] != "check" or "retire" in test:
            return test
        latest = vendor.offer()
        if mode == "cached" and terms(latest) != terms(cached):
            return {"status": "outdated"}
        current = b.head(latest)
    elif mode == "origin":
        latest = vendor.offer()
        current = b.head(latest)
    else:
        current = vendor.head()
        exact = cached if cached is not None and b.head(cached) == current else None
        action = b.device(path, "plan", b.envelope(current, exact), clock=clock)
        if action["status"] != "refresh" or "retire" in action:
            return action
        latest = vendor.offer()
        if b.head(latest) != current:
            # A newer body can arrive between two reads. Require the new head too.
            current = vendor.head()
    return b.device(path, "plan", b.envelope(current, latest), clock=clock)


def check(path, vendor, cached=None, mode="head", *, clock=b.now):
    action = prepare(path, vendor, cached, mode, clock=clock)
    if action["status"] != "check" or "retire" in action:
        return action
    # The cart adapter receives only buyer-authorized offer terms, not the local policy.
    cart = vendor.cart(action["sku"], action["qty"], action["code"])
    b.fields(cart, ("sku", "qty", "code", "checked_ms", "total", "stock", "applied"))
    proof = {**cart, "request": action["request"]}
    return b.device(path, "quote", b.envelope(vendor.head(), proof), clock=clock)


def begin(path, vendor, card, *, clock=b.now):
    return b.device(path, "begin", b.envelope(vendor.head(), card), clock=clock)


def receipt(path, vendor, card, interval=None, *, clock=b.now):
    proof = {"card": card, "outcome": "failed"}
    if interval is not None:
        start, stop = interval
        proof.update(outcome="shown", start_ms=start, stop_ms=stop)
    return b.device(path, "receipt", b.envelope(vendor.head(), proof), clock=clock)
