"""Reconcile the latest issued row with a single local inbox. Never sends a banner."""

import json
import runpy
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_firstreturn as app
else:
    app = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("Return.py"))))


def review(path, page, quote, now, displayed=None):
    """Use a fresh trusted quote, once before rendering and again before storing a receipt."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        shop, sku, seq, price, cap, active = app.current(db)
        if not active:
            return {"status": "off"}
        app.validate(page)
        app.need(page["store"] == shop and page["sku"] == sku)
        if page["last"] != seq or page["price"] != price:
            return {"status": "changed"}
        found = db.execute("SELECT amount FROM issued WHERE seq=?", (seq,)).fetchone()
        if not found:
            return {"status": "empty"}
        db.execute(
            "CREATE TABLE IF NOT EXISTS screen_receipt(seq INTEGER PRIMARY KEY,at INTEGER)"
        )
        if db.execute("SELECT 1 FROM screen_receipt WHERE seq=?", (seq,)).fetchone():
            return {"status": "acknowledged"}
        app.need(
            type(quote) is dict
            and set(quote)
            == {
                "store",
                "sku",
                "currency",
                "last",
                "amount",
                "units",
                "validUntil",
                "status",
            }
        )
        for label in ("store", "sku", "currency", "last"):
            app.need(
                type(quote[label]) is type(page[label]) and quote[label] == page[label]
            )
        app.need(app.integer(quote["units"]) == 1)
        if app.integer(now) >= app.integer(quote["validUntil"]):
            return {"status": "expired"}
        if app.integer(quote["status"]) != 201:
            return {"status": "unavailable"}
        amount = app.integer(quote["amount"])
        if amount != found[0] or not price <= amount <= cap:
            return {"status": "changed"}
        card = {"store": shop, "sku": sku, "version": seq, "amount": amount}
        if displayed is None:
            return {"status": "upsert", "card": card}
        app.need(
            type(displayed) is dict
            and displayed == card
            and all(type(displayed[k]) is type(v) for k, v in card.items())
        )
        db.execute("INSERT INTO screen_receipt VALUES(?,?)", (seq, now))
        return {"status": "recorded"}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Use Inbox.py local.db")
    payload = sys.stdin.buffer.read(2_000_001)
    app.need(len(payload) <= 2_000_000)
    print(json.dumps(review(sys.argv[1], **app.read_json(payload.decode("utf8")))))
