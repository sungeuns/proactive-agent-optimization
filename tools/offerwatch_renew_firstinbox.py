"""Single-owner, local inbox. The owner must hide old cards before every sync."""

import argparse
import json
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path

if __package__:
    from . import offerwatch_renew_firstgrid_split as pages
elif __file__.endswith("offerwatch_renew_firstinbox.py"):
    import offerwatch_renew_firstgrid_split as pages
else:
    import Pages as pages

need = pages.need


def clock(ms):
    if ms is None:
        return time.time_ns() // 1_000_000
    need(type(ms) is int and ms > 0)
    return ms


@contextmanager
def write(db, create=False):
    need(not db.is_symlink())
    if create and not db.exists():
        db.touch(mode=0o600)
    need(db.is_file())
    with closing(sqlite3.connect(db)) as c, c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        if create:
            c.execute("""CREATE TABLE IF NOT EXISTS source (
                store TEXT PRIMARY KEY, at INTEGER, digest TEXT, tick INTEGER
            )""")
            c.execute("""CREATE TABLE IF NOT EXISTS slot (
                store TEXT, sku TEXT, pid INTEGER, cap INTEGER, price INTEGER,
                start INTEGER, stop INTEGER, phase TEXT, card TEXT, request TEXT,
                approved INTEGER, until INTEGER, PRIMARY KEY(store,sku)
            )""")
        yield c


def sync(folder, watch, db, ms=None):
    """Replace a store's entire private selection. Only a new request can authorize a quote."""
    with write(db, True) as c:
        now = clock(ms)
        active, rows, _, manifest = pages.read_current(folder, watch, now // 1000)
        store = watch["store"]
        last = c.execute("SELECT * FROM source WHERE store=?", (store,)).fetchone()
        old = {
            x["sku"]: x for x in c.execute("SELECT * FROM slot WHERE store=?", (store,))
        }
        c.execute("DELETE FROM slot WHERE store=?", (store,))
        if not active:
            return []
        at, digest = manifest["asof"], manifest["files"]["all.html"]
        if last:
            need(
                now >= last["tick"]
                and (at > last["at"] or (at, digest) == (last["at"], last["digest"]))
            )
        c.execute(
            "INSERT OR REPLACE INTO source VALUES(?,?,?,?)", (store, at, digest, now)
        )
        requests = []
        for sku, item in active.items():
            row, prev = rows[sku], old.get(sku)
            pid, cap = item["id"], item["cap"]
            same = prev and (prev["pid"], prev["cap"]) == (pid, cap)
            waiting = (
                same
                and prev["phase"] in ("waiting", "ready")
                and now < prev["stop"] * 1000
            )
            armed = same and prev["phase"] == "armed"
            price, start, stop = row["price"], row["start"], row["stop"]
            phase, key, request = "idle", None, None
            if price > cap:
                phase = "armed"
            elif (armed or waiting) and now < stop * 1000:
                if row["stock"]:
                    phase = "waiting"
                    key = prev["card"] if waiting else secrets.token_hex(16)
                    request = secrets.token_hex(16)
                    requests.append(
                        {
                            "store": store,
                            "sku": sku,
                            "id": pid,
                            "price": price,
                            "stop": stop,
                            "request": request,
                        }
                    )
                else:
                    phase = "armed"
            c.execute(
                "INSERT INTO slot VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    store,
                    sku,
                    pid,
                    cap,
                    price,
                    start,
                    stop,
                    phase,
                    key,
                    request,
                    None,
                    None,
                ),
            )
    return requests


def validate(c, folder, watch, msg, now, phase):
    active, rows, _, manifest = pages.read_current(folder, watch, now // 1000)
    need(active and watch["store"] == msg["store"])
    store, sku = msg["store"], msg["sku"]
    src = c.execute("SELECT * FROM source WHERE store=?", (store,)).fetchone()
    need(
        src
        and src["tick"] <= now
        and (src["at"], src["digest"])
        == (manifest["asof"], manifest["files"]["all.html"])
    )
    item = active[sku]
    row = rows[sku]
    state = c.execute(
        "SELECT * FROM slot WHERE store=? AND sku=?", (store, sku)
    ).fetchone()
    need(
        state
        and state["phase"] == phase
        and state["request"]
        and state["request"] == msg["request"]
    )
    need(state["pid"] == item["id"] and state["cap"] == item["cap"] and row["stock"])
    need(
        all(state[k] == row[k] for k in ("price", "start", "stop"))
        and now < 1000 * row["stop"]
    )
    return state, src["tick"]


def review(folder, watch, db, quote, ms=None):
    """The trusted local cart adapter must fetch a *new* quote after sync."""
    need(
        type(quote) is dict
        and set(quote)
        == {
            "store",
            "sku",
            "id",
            "price",
            "stop",
            "request",
            "quantity",
            "currency",
            "fee",
            "stock",
            "total",
            "checked_ms",
        }
    )
    for k in ("id", "price", "stop", "quantity", "fee", "total", "checked_ms"):
        need(type(quote[k]) is int)
    need(
        quote["currency"] == "KRW" and quote["quantity"] == 1 and quote["stock"] is True
    )
    need(quote["fee"] >= 0 and quote["total"] == quote["price"] + quote["fee"])
    with write(db) as c:
        now = clock(ms)
        s, tick = validate(c, folder, watch, quote, now, "waiting")
        need(
            (quote["id"], quote["price"], quote["stop"])
            == (s["pid"], s["price"], s["stop"])
        )
        until = min(quote["checked_ms"] + 30000, s["stop"] * 1000)
        need(tick <= quote["checked_ms"] <= now < until)
        identity = (s["store"], s["sku"])
        if quote["total"] > s["cap"]:
            c.execute("UPDATE slot SET request=NULL WHERE store=? AND sku=?", identity)
            return {"action": "over"}
        c.execute(
            "UPDATE slot SET phase='ready',approved=?,until=? WHERE store=? AND sku=?",
            (now, until, *identity),
        )
        card = {
            "action": "replace",
            "store": s["store"],
            "sku": s["sku"],
            "id": s["pid"],
            "card": s["card"],
            "total": quote["total"],
            "until_ms": until,
            "request": s["request"],
        }
    return card


def shown(folder, watch, db, receipt, ms=None):
    """For the trusted owner after checking visibility. No claim of human attention."""
    need(type(receipt) is dict and set(receipt) == {"store", "sku", "request", "card"})
    with write(db) as c:
        now = clock(ms)
        s, _ = validate(c, folder, watch, receipt, now, "ready")
        need(s["card"] == receipt["card"] and s["approved"] <= now < s["until"])
        c.execute(
            """UPDATE slot SET phase='idle',card=NULL,request=NULL,approved=NULL,until=NULL
                      WHERE store=? AND sku=?""",
            (s["store"], s["sku"]),
        )
    return {"action": "recorded"}


def demo():
    # Local fixtures. Reopening the database intentionally loses the first callback.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root / "private.db"
        watch = {
            "store": "trial",
            "items": [{"id": 10, "sku": "OW-01", "cap": 110000, "enabled": True}],
        }
        t = 1900000000
        for i, price in enumerate([118000, 105000]):
            folder = root / str(i)
            row = {
                "id": 10,
                "sku": "OW-01",
                "price": price,
                "name": "가방",
                "stock": True,
                "start": t - 10,
                "stop": t + 80,
            }
            pages.publish({"store": "trial", "asof": t + i, "public": [row]}, folder)
            jobs = sync(folder, watch, db, (t + i) * 1000)
        cards = []
        for i, fee in enumerate((5000, 0)):
            now = (t + 2 + i) * 1000
            if i:
                jobs = sync(folder, watch, db, now)
            q = dict(
                **jobs[0],
                checked_ms=now,
                quantity=1,
                stock=True,
                currency="KRW",
                fee=fee,
                total=105000 + fee,
            )
            cards.append(review(folder, watch, db, q, now))
        step = {k: cards[-1][k] for k in ("store", "sku", "request", "card")}
        shown(folder, watch, db, step, now)
        return {
            "same_card": cards[0]["card"] == cards[1]["card"],
            "totals": [r["total"] for r in cards],
            "after_receipt": sync(folder, watch, db, now),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("demo")
    for name in ("sync", "review", "shown"):
        sub = subs.add_parser(name)
        for field in ("folder", "watch", "db"):
            sub.add_argument(field, type=Path)
        if name != "sync":
            sub.add_argument("message", type=Path)
    a = parser.parse_args()
    try:
        if a.action == "demo":
            out = demo()
        else:
            args = (a.folder, pages.content(pages.load(a.watch)), a.db)
            if a.action == "sync":
                out = sync(*args)
            else:
                f = review if a.action == "review" else shown
                out = f(*args, pages.content(pages.load(a.message)))
    except (
        sqlite3.Error,
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        OverflowError,
        AttributeError,
        RecursionError,
    ):
        raise SystemExit("Hold. Clear old displays and check current inputs.")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
