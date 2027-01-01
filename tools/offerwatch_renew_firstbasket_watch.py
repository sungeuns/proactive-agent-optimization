"""One existing basket, one consent and a host-confirmed local display."""

import json
import os
import uuid
from contextlib import closing

from . import offerwatch_renew_firstbasket_cart as cart
from . import offerwatch_renew_firstrelay_watch as storage

basket, need, number = cart.basket, cart.need, cart.number
now, load, cancel = storage.now, storage.load, storage.cancel


def assess(rec, t):
    return basket.evaluate(
        rec["board"],
        rec["skus"],
        rec["register"],
        rec["limit"],
        rec["intent"],
        number(t, 10**13) // 1000,
    )


def status(rec, t):
    if not rec["active"]:
        return {"action": "cancelled"}
    if rec.get("done"):
        return {"action": "done"}
    if rec.get("pending"):
        return {"action": "lookup"}
    if t >= rec["board"]["until"] * 1000:
        return {"action": "expired"}
    result = assess(rec, t)
    current = result["current"]
    output = {
        "action": "observing",
        "edition": result["edition"],
        "state": current["state"],
    }
    if result["reason"]:
        output.update(
            action="check_cart",
            reason=result["reason"],
            subtotal=current["subtotal"],
            shipping=current["shipping"],
            total=current["total"],
        )
    return output


def start(path, doc, names, limit, intent, clock=now):
    basket.validate(doc)
    t = clock()
    need(t < doc["until"] * 1000)
    state = {
        "active": True,
        "skus": basket.selection(names),
        "board": doc,
        "limit": limit,
        "intent": intent,
        "register": doc["to"],
        "ticket": uuid.uuid4().hex,
    }
    need(assess(state, t)["initiallyAvailable"])
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with closing(storage.desk.open_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE personal (id INTEGER PRIMARY KEY CHECK(id=1),value TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO personal VALUES(1,?)",
            (json.dumps(state, separators=(",", ":")),),
        )
    return status(state, t)


def receive(path, doc, clock=now):
    prior = load(path)
    t = clock()
    if not prior["active"] or prior.get("done") or t >= prior["board"]["until"] * 1000:
        return status(prior, t)
    merged = basket.merge(prior["board"], doc)
    need(merged["frames"][-1][1] <= t // 1000)
    current = prior | {"board": merged}
    out = status(current, t)
    storage.update(path, prior, current)
    return out


def accept(path, state, receipt, t):
    offer = state["pending"]
    need(
        type(receipt) is dict
        and set(receipt) == {"ticket", "seq", "skus", "reason", "total", "shown_ms"}
    )
    number(receipt["seq"], 129)
    number(receipt["total"], basket.LIMIT)
    need(all(offer[k] == v for k, v in receipt.items() if k != "shown_ms"))
    shown = number(receipt["shown_ms"], 10**13)
    need(offer["start"] <= shown <= t and shown < offer["before_ms"])
    storage.update(path, state, {"active": True, "done": receipt})
    return {"action": "done", "reason": offer["reason"], "total": offer["total"]}


def review(path, ask, share=False, clock=now):
    state = load(path)
    if not state["active"] or state.get("done"):
        return status(state, clock())
    if state.get("pending"):
        receipt = ask("lookup", {"ticket": state["ticket"]})
        if receipt is not None:
            return accept(path, state, receipt, clock())
    base = state.copy()
    base.pop("pending", None)
    start_ms = clock()
    decision = status(base, start_ms)
    if decision["action"] != "check_cart":
        return decision
    doc = state["board"]
    check = assess(base, start_ms)
    current = check["current"]
    stop = min(doc["until"] * 1000, start_ms + cart.MAX_AGE)
    group = [row[0] for row in current["items"].values()] if share else []
    source = {"shop": doc["shop"], "series": doc["series"]}
    raw = ask("products", source | {"path": cart.path(group)})
    cart.products(raw, current["items"])
    seen = clock()
    need(start_ms <= seen < stop and load(path) == state)
    raw = ask("cart", source | {"path": cart.CART})
    total = cart.verify(raw, current, state["limit"])
    t = clock()
    need(seen <= t < stop)
    offer = {
        "ticket": state["ticket"],
        "skus": list(state["skus"]),
        "seq": doc["to"],
        "subtotal": current["subtotal"],
        "shipping": current["shipping"],
        "total": total,
        "reason": check["reason"],
        "start": t,
        "before_ms": stop,
    }
    pending = base | {"pending": offer}
    storage.update(path, state, pending)
    need(load(path) == pending and t <= clock() < stop)
    answer = ask("show", offer | {"skus": list(offer["skus"])})
    if answer is None:
        return {"action": "pending"}
    return accept(path, pending, answer, clock())
