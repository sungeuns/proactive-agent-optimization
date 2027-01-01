"""One canonical parse per private wake, with independent consent and carts.

Only for simultaneous watches on the same authenticated page, device and user.
The host owns those boundaries. Consume each result immediately. The existing
Islands registration, consent, SQLite and single-use rules apply unchanged.
"""

import sqlite3

from . import lantern_board_watch as agent
from . import lantern_islands as islands
from .lantern_cart import INVALID, delivered, integer, need


class _Index:
    """Only immutable validated offers survive the first read of this wake."""

    def __init__(self, page, fetch):
        self.page = page
        self.fetch = fetch
        self.ready = False
        self.body = None
        self.attempted = False

    def read(self):
        if self.fetch is not None:
            fetch, self.fetch = self.fetch, None
            self.body = self.page.body(*fetch(self.page.path()))
        need(self.body is not None)

    def match(self, watch):
        if not self.attempted:
            self.attempted = True
            notices = islands._canonical(self.body, returning=True)
            need(notices.offers[0].marked)
            self.by_id = {}
            self.by_sku = {}
            self.offers = {}
            for offer in notices.offers:
                for pid, sku in offer.items:
                    self.by_id[pid] = sku
                    self.by_sku[sku] = pid
                    self.offers[pid] = None if pid in self.offers else offer
            self.ready = True
        need(self.ready)
        need(
            self.by_id.get(watch.item, watch.sku) == watch.sku
            and self.by_sku.get(watch.sku, watch.item) == watch.item
        )
        return self.offers.get(watch.item)


def _decide(check, watch, baseline, index, read_cart):
    check.tick()
    index.read()
    now = check.tick()
    notice = index.match(watch)
    if not notice or now + 600 > notice.end * 1000:
        return "no_candidate", None
    code = notice.code
    order = watch.watch(code, notice.end)
    if code == baseline:
        return "existing", None
    check.until = min(check.until, notice.end * 1000)
    check.tick()
    response = read_cart(watch, code.lower())
    check.tick()
    merchant, fresh, cart = response
    need(merchant == watch.merchant and fresh is True)
    total = delivered(order, cart)
    need(cart["items"][0]["type"] == "simple" and total <= watch.ceiling)
    check.tick()
    return "ready", {
        "sku": watch.sku,
        "coupon": code,
        "krw": total,
        "until": check.until,
    }


def _one(db, watch, binding, index, clock, permitted, read_cart):
    def grant(marked, *, digest):
        need(marked is True and digest is True)
        return permitted(watch, marked=True, digest=True, partial=True, shared=True)

    need(not db.in_transaction and getattr(db, "autocommit", None) is not True)
    with db:
        db.execute("BEGIN IMMEDIATE")
        [(pin, baseline, last, state)] = db.execute("SELECT * FROM board")
        need(
            pin == islands._pin(binding, baseline, state)
            and integer(last)
            and last >= watch.start
        )
        if state in ("spent", "revoked"):
            return state, None
        check = agent._Check(clock, grant, True, True, last, watch.until)
        try:
            result = _decide(check, watch, baseline, index, read_cart)
        except agent._Revoked:
            result = "revoked", None
        except (*INVALID, OSError, OverflowError, RecursionError):
            result = "retry", None
        if result[0] in ("ready", "revoked"):
            state = "spent" if result[0] == "ready" else "revoked"
            db.execute(
                "UPDATE board SET pin=?, baseline=NULL, last=?, state=?",
                (islands._pin(binding, None, state), check.last, state),
            )
        else:
            db.execute("UPDATE board SET last=?", (check.last,))
    return result


def wake_many(entries, page, *, clock, permitted, fetch, read_cart):
    """Yield outcomes in order for 1 to 100 distinct marked subscriptions.

    The first authorized watch opens the one public read. A broken page fails
    every subsequent lookup. Each candidate needs a new private guest cart.
    A five-second limit includes time the caller spends between yields.
    """
    need(type(entries) is tuple and 1 <= len(entries) <= 100)
    subjects = set()
    dbs = set()
    bound = []
    for entry in entries:
        need(type(entry) is tuple and len(entry) == 2)
        db, watch = entry
        binding = agent._binding(watch, page, True, True)
        need(watch.item not in subjects and id(db) not in dbs)
        subjects.add(watch.item)
        dbs.add(id(db))
        bound.append((db, watch, binding))
    start = last = clock()
    need(integer(start))
    index = _Index(page, fetch)

    def tick():
        nonlocal last
        need(last is not None)
        now = clock()
        if not integer(now) or not last <= now <= start + 5000:
            last = None
            raise ValueError("Invalid group clock")
        last = now
        return now

    for db, watch, binding in bound:
        try:
            result = _one(db, watch, binding, index, tick, permitted, read_cart)
        except (*INVALID, sqlite3.Error, OSError, OverflowError, RecursionError):
            result = "retry", None
        yield result
