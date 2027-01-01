"""Local single-writer watches with independent consent for discounts and restocks."""

import json
import sqlite3
import uuid
from contextlib import closing

from . import offerwatch_renew_firstfleet as fleet
from . import offerwatch_renew_firststock_public as public

need, app = fleet.need, fleet.app
put, get = fleet.put, fleet.get
cancel = fleet.cancel
ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, RecursionError)


def start(path, shop, roster, style):
    need(style in public.MEDIA)
    fleet.start(path, shop, roster, len(roster), "json")
    with closing(sqlite3.connect(path)) as db:
        put(db, "profile", "stock", style)


def register(path, key, watch, intent, quote, t):
    app.base.label(key)
    need(intent in public.INTENT)
    app.review(watch, None, quote, t)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        shop, roster, _, _ = get(db, "profile", "reader")
        need(get(db, "profile", "stock") in public.MEDIA)
        need(
            watch["shop"] == shop
            and watch["sku"] in roster
            and get(db, "watches", key) is None
        )
        put(
            db,
            "watches",
            key,
            {
                "w": watch,
                "intent": intent,
                "anchor": quote["extensions"][app.EXT]["now"] + ["in"],
                "ticket": uuid.uuid4().hex,
                "pending": None,
                "high": quote["total"] > watch["limit"],
                "out": False,
            },
        )


def finish(db, key, state, answer, t):
    need(
        type(answer) is dict
        and set(answer) == {"ticket", "seq", "total", "shown_ms", "reason", "sku"}
    )
    pending = state["pending"]
    need(
        pending
        and answer["reason"] == pending["reason"]
        and answer["sku"] == state["w"]["sku"]
    )
    return fleet.finish(
        db,
        key,
        state,
        {k: v for k, v in answer.items() if k not in ("reason", "sku")},
        t,
    )


def act(db, key, state, h, ask, clock):
    w = state["w"]
    row = h["now"]
    need(h["sku"] == w["sku"])
    high, out = public.evidence(h, state["anchor"], w["limit"])
    state = state | {"high": state["high"] or high, "out": state["out"] or out}
    put(db, "watches", key, state)
    if clock() >= min(row[4], w["until"]) * 1000:
        return "expired"
    reason = public.reason(state["high"], state["out"], state["intent"])
    if (
        h["stock"] != "in"
        or not reason
        or public.amount(row) > w["limit"]
        or row[0] == state["anchor"][0]
    ):
        return "quiet"
    raw, t = ask("cart", key, {"sku": w["sku"]})
    q = fleet.cart.extract(raw, w["shop"], w["sku"], t, clock())
    app.review(w, None, q, clock())
    need(q["extensions"][app.EXT]["now"] == row and q["total"] == public.amount(row))
    end = min(w["until"] * 1000, row[4] * 1000, t + app.base.MAX_AGE)
    p = {
        "start": clock(),
        "before_ms": end,
        "seq": row[0],
        "total": q["total"],
        "reason": reason,
    }
    nxt = state | {"pending": p}
    put(db, "watches", key, nxt)
    need(clock() < end)
    answer = ask("show", key, p | {"ticket": state["ticket"], "sku": w["sku"]})
    return finish(db, key, nxt, answer, clock()) if answer is not None else "pending"


def tick(path, fetch, ask, clock):
    """On a missing acknowledgement look up the saved ticket before another display."""
    results = {}
    active = {}
    with closing(sqlite3.connect(path)) as db:
        mode = get(db, "profile", "stock")
        shop, roster, _, _ = get(db, "profile", "reader")
        need(mode in public.MEDIA)
        for key, value in list(db.execute("SELECT id,value FROM watches ORDER BY id")):
            s = json.loads(value)
            if not s:
                continue
            if s["pending"]:
                try:
                    answer = ask("lookup", key, {"ticket": s["ticket"]})
                    if answer is not None:
                        results[key] = finish(db, key, s, answer, clock())
                        continue
                except ERRORS:
                    results[key] = "retry"
                    continue
            if clock() >= s["w"]["until"] * 1000:
                fleet.close(db, key)
                results[key] = "expired"
            else:
                active[key] = s
        if not active:
            return results
        prior = get(db, "cache", "page")
        try:
            reply = fetch(mode, prior["etag"] if prior else None)
            fresh, (name, version, values) = public.checked(reply, mode, prior)
            need(name == shop and version[1] * 1000 <= clock())
            partial = mode == "join" or (mode == "blocked" and not values)
            need(set(values) <= set(roster) and (partial or list(values) == roster))
            if prior and fresh != prior:
                before = public.parse(prior["body"], mode)[1]
                need(before[0] < version[0] and before[1] <= version[1])
            if prior != fresh:
                put(db, "cache", "page", fresh)
        except ERRORS:
            return results | dict.fromkeys(active, "retry")
        for key, s in active.items():
            h = values.get(s["w"]["sku"])
            if h is None:
                results[key] = "unavailable"
                continue
            try:
                results[key] = act(db, key, s, h, ask, clock)
            except ERRORS:
                results[key] = "retry"
    return results
