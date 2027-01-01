"""One device, one permission group. Keep interests, receipts and cart handling private."""

import json
import os
import uuid
from contextlib import closing

from . import offerwatch_renew_firstdesk_cli as desk
from . import offerwatch_renew_firstrelay as relay

need, number = relay.need, relay.number
now = desk.now


def read(db):
    row = db.execute("SELECT value FROM personal WHERE id=1").fetchone()
    need(row)
    return json.loads(row[0])


def update(path, prior, new):
    with closing(desk.open_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        need(read(db) == prior)
        db.execute(
            "UPDATE personal SET value=? WHERE id=1",
            (json.dumps(new, separators=(",", ":")),),
        )


def load(path):
    with closing(desk.open_db(path)) as db:
        return read(db)


def start(path, doc, limit, intent, *, sku=None, prefix=None, clock=now):
    need((sku is None) != (prefix is None))
    relay.validate(doc)
    t = clock()
    need(doc["frames"][-1][1] * 1000 <= t < doc["until"] * 1000)
    record = {
        "board": doc,
        "limit": limit,
        "intent": intent,
        "sku": sku,
        "prefix": prefix,
        "register": doc["to"],
        "active": True,
        "pending": {},
        "done": {},
    }
    result = status(record, t)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with closing(desk.open_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE personal (id INTEGER PRIMARY KEY CHECK(id=1),value TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO personal VALUES(1,?)",
            (json.dumps(record, separators=(",", ":")),),
        )
    return result


def status(rec, t):
    if not rec["active"]:
        return {"action": "cancelled"}
    doc = rec["board"]
    now_s = number(t, 10**13) // 1000
    if now_s >= doc["until"]:
        return {"action": "expired"}
    choices = relay.decisions(
        doc,
        rec["register"],
        rec["limit"],
        rec["intent"],
        now_s,
        sku=rec["sku"],
        prefix=rec["prefix"],
    )
    return {
        "action": "observing",
        "edition": doc["to"],
        "pending": sorted(rec["pending"]),
        "candidates": {
            name: v["reason"]
            for name, v in choices.items()
            if name not in rec["done"] and name not in rec["pending"]
        },
    }


def receive(path, packet, clock=now):
    before = load(path)
    if not before["active"]:
        return {"action": "cancelled"}
    current = relay.merge(before["board"], packet)
    after = before | {"board": current}
    result = status(after, clock())
    if result["action"] != "expired":
        update(path, before, after)
    return result


def cancel(path):
    before = load(path)
    update(path, before, {"active": False})
    return {"action": "cancelled"}


def accept(path, before, name, receipt, clock):
    p = before["pending"][name]
    need(
        type(receipt) is dict
        and set(receipt) == {"ticket", "sku", "seq", "total", "reason", "shown_ms"}
    )
    need(all(p[k] == v for k, v in receipt.items() if k != "shown_ms"))
    number(receipt["seq"], 129)
    number(receipt["total"], 2 * 10**9)
    shown = number(receipt["shown_ms"], 10**13)
    need(p["start"] <= shown <= clock() and shown < p["before_ms"])
    pending = before["pending"].copy()
    del pending[name]
    update(
        path,
        before,
        before | {"pending": pending, "done": before["done"] | {name: receipt}},
    )
    return {"action": "done", "sku": name, "total": p["total"], "reason": p["reason"]}


def review(path, name, ask, clock=now):
    """The trusted host binds the shop and authenticated guest session to both reads."""
    relay.label(name)
    rec = load(path)
    if not rec["active"]:
        return {"action": "cancelled"}
    if name in rec["done"]:
        return {"action": "done"}
    saved = rec["pending"].get(name)
    if saved:
        found = ask("lookup", {"ticket": saved["ticket"]})
        if found is not None:
            return accept(path, rec, name, found, clock)
    doc = rec["board"]
    t = clock()
    if t >= doc["until"] * 1000:
        return {"action": "expired"}
    candidate = relay.decisions(
        doc,
        rec["register"],
        rec["limit"],
        rec["intent"],
        t // 1000,
        sku=rec["sku"],
        prefix=rec["prefix"],
    ).get(name)
    if not candidate:
        return {"action": "observing"}
    prompt = {
        "shop": doc["shop"],
        "series": doc["series"],
        "id": candidate["id"],
        "sku": name,
    }
    raw = ask("products", prompt.copy())
    seen = clock()
    need(t <= seen < doc["until"] * 1000)
    items = relay.desk.reduce_items(relay.desk.native(raw))
    need(items.get(name) == (candidate["id"], candidate["price"]))
    raw = ask("cart", prompt.copy())
    received = clock()
    current = {
        "ids": {name: candidate["id"]},
        "seen": seen,
        "page": {
            "items": [
                {
                    "sku": name,
                    "stock": "in",
                    "now": [
                        doc["to"],
                        seen // 1000,
                        candidate["price"],
                        candidate["fee"],
                        doc["until"],
                    ],
                }
            ]
        },
    }
    proof = desk.cart.confirm(raw, current, name, rec["limit"], received, clock())
    display = proof | {
        "reason": candidate["reason"],
        "ticket": saved["ticket"] if saved else uuid.uuid4().hex,
        "start": clock(),
    }
    need(received <= display["start"] < display["before_ms"])
    pending = rec | {"pending": rec["pending"] | {name: display}}
    update(path, rec, pending)
    need(load(path) == pending and display["start"] <= clock() < display["before_ms"])
    answer = ask("show", display.copy())
    if answer is None:
        return {"action": "pending"}
    return accept(path, pending, name, answer, clock)
