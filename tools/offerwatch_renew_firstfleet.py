"""Single-writer pilot. Public groups can be shared. Private cart and display stay per watch."""

import json
import sqlite3
import uuid
from contextlib import closing

from . import offerwatch_renew_firstfleet_cart as cart
from . import offerwatch_renew_firstfleet_public as public

app, need = public.app, public.need


def put(db, table, key, value):
    with db:
        db.execute(
            f"INSERT OR REPLACE INTO {table} VALUES (?,?)", (key, json.dumps(value))
        )


def start(path, shop, roster, size, style):
    need(style in public.MEDIA and 1 <= len(roster) <= 1000 and str(path) != ":memory:")
    app.number(size, 1001)
    roster = sorted(app.base.label(k) for k in roster)
    need(len(set(roster)) == len(roster))
    with closing(sqlite3.connect(path)) as db, db:
        for table in ("profile", "cache", "watches"):
            db.execute(
                f"CREATE TABLE {table}(id TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
        put(db, "profile", "reader", [app.base.label(shop), roster, size, style])


def get(db, table, key):
    row = db.execute(f"SELECT value FROM {table} WHERE id=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def register(path, key, w, q, t):
    app.base.label(key)
    app.review(w, None, q, t)
    row = q["extensions"][app.EXT]["now"]
    with closing(sqlite3.connect(path)) as db:
        shop, roster, _, _ = get(db, "profile", "reader")
        need(w["shop"] == shop and w["sku"] in roster and not get(db, "watches", key))
        put(
            db,
            "watches",
            key,
            {
                "w": w,
                "anchor": row,
                "high": q["total"] > w["limit"],
                "ticket": uuid.uuid4().hex,
                "pending": None,
            },
        )


def close(db, key):
    put(db, "watches", key, {})


def cancel(path, key):
    with closing(sqlite3.connect(path)) as db:
        need(get(db, "watches", key))
        close(db, key)


def finish(db, key, state, receipt, t):
    pending = state["pending"]
    need(
        type(receipt) is dict and set(receipt) == {"ticket", "seq", "total", "shown_ms"}
    )
    need(
        receipt["ticket"] == state["ticket"]
        and app.number(receipt["seq"], 2**53) == pending["seq"]
    )
    need(app.number(receipt["total"], 2 * 10**9) == pending["total"])
    shown = app.number(receipt["shown_ms"], 10**13)
    need(pending["start"] <= shown <= t and shown < pending["before_ms"])
    close(db, key)
    return "done"


def act(db, key, state, h, ask, clock):
    w = state["w"]
    row = h["now"]
    limit = w["limit"]
    total = sum(row[2:4])
    choice = public.signal.route(state["anchor"], h, limit)
    if not state["high"] and (total > limit or choice == "cart"):
        state = state | {"high": True}
        put(db, "watches", key, state)
    if clock() >= min(w["until"], row[4]) * 1000:
        return "expired"
    if not state["high"] or total > limit or row[0] == state["anchor"][0]:
        return "uncertain" if choice == "uncertain" else "quiet"
    raw, received = ask("cart", key, {"sku": w["sku"]})
    q = cart.extract(raw, w["shop"], w["sku"], received, clock())
    app.review(w, None, q, clock())
    need(q["extensions"][app.EXT]["now"] == row and q["total"] == total)
    end = min(received + app.base.MAX_AGE, w["until"] * 1000, row[4] * 1000)
    p = {"seq": row[0], "total": total, "start": clock(), "before_ms": end}
    nxt = state | {"pending": p}
    put(db, "watches", key, nxt)
    need(clock() < end)
    answer = ask("show", key, p | {"ticket": state["ticket"], "sku": w["sku"]})
    return finish(db, key, nxt, answer, clock()) if answer is not None else "pending"


def tick(path, fetch, ask, clock):
    """Reopen each tick. A rejected group or private cart cannot authorize another item."""
    errors = (KeyError, ValueError, TypeError, IndexError, RecursionError, OSError)
    results = {}
    with closing(sqlite3.connect(path)) as db:
        shop, roster, size, style = get(db, "profile", "reader")
        indices = {sku: i // size for i, sku in enumerate(roster)}
        groups = {}
        for key, raw in list(db.execute("SELECT id,value FROM watches ORDER BY id")):
            state = json.loads(raw)
            if not state:
                continue
            w = state["w"]
            if state["pending"]:
                try:
                    receipt = ask("lookup", key, {"ticket": state["ticket"]})
                    if receipt is not None:
                        results[key] = finish(db, key, state, receipt, clock())
                        continue
                except errors:
                    results[key] = "retry"
                    continue
            if clock() >= w["until"] * 1000:
                close(db, key)
                results[key] = "expired"
                continue
            groups.setdefault(indices[w["sku"]], []).append((key, state))
        for group, rows in groups.items():
            try:
                old = get(db, "cache", str(group))
                reply = fetch(style, group, old["etag"] if old else None)
                fresh, page = public.checked(reply, style, old)
                items = {h["sku"]: h for h in page["items"]}
                need(
                    shop == page["shop"]
                    and list(items) == roster[group * size : (group + 1) * size]
                )
                head = page["items"][0]["now"]
                need(head[1] * 1000 <= clock())
                if old and old != fresh:
                    prior = public.parse(old["body"], style)["items"][0]["now"]
                    need(prior[0] < head[0] and prior[1] <= head[1])
                if fresh != old:
                    put(db, "cache", str(group), fresh)
            except errors:
                results.update({key: "retry" for key, _ in rows})
                continue
            for key, state in rows:
                try:
                    results[key] = act(
                        db, key, state, items[state["w"]["sku"]], ask, clock
                    )
                except errors:
                    results[key] = "retry"
    return results
