"""Offline example for one user, device, approved page and next coupon.

The trusted host re-supplies the same Subscription, Page and mode on each wake.
It binds the callbacks and clock to this user's grant and store. Use a private,
single-writer SQLite database. The binding digest checks equality only. Treat
the file as private even though it omits raw addresses, page bodies and carts.

Single mode excludes the code seen at enrollment. In digest mode the host
approves a complete page of offers. Only the enrollment code linked to the
watched item is retained. A known code newly covering that item can qualify.

One successful return consumes the watch before handing off to the host.
A crash after commit can lose that handoff. A lost database, a second device
or a new registration shares no deduplication history. No replay or delivery
service is included. Renew consent with a new watch and baseline.
"""

import hashlib
import json
from dataclasses import astuple

from . import lantern_board as b
from . import lantern_board_digest as d
from .lantern_bulletin_agent import Subscription
from .lantern_cart import INVALID, delivered, integer, need


def _binding(watch, page, marked, digest):
    need(type(watch) is Subscription and type(page) is b.Page)
    need(type(marked) is bool and type(digest) is bool and b.valid_id(watch.item))
    need(watch.merchant == page.merchant)
    watch.watch("pending", (watch.until + 999) // 1000)
    page.path()
    fields = [astuple(watch), astuple(page), marked]
    if digest:
        fields.append("digest")  # Preserve existing single-offer registrations.
    pin = json.dumps(fields, separators=(",", ":"))
    return hashlib.sha256(pin.encode()).digest()


def _digest(html, watch, marked):
    notices = d.parse(html)
    need(notices.offers[0].marked is marked)
    for offer in notices.offers:
        for pid, sku in offer.items:
            need((pid == watch.item) == (sku == watch.sku))
    return notices


class _Revoked(ValueError):
    pass


class _Check:
    def __init__(self, clock, permitted, marked, digest, last, until):
        self.clock = clock
        self.permitted = permitted
        self.marked = marked
        self.digest = digest
        self.last = last
        self.until = until
        self.start = None

    def tick(self):
        grant = (
            self.permitted(self.marked, digest=True)
            if self.digest
            else self.permitted(self.marked)
        )
        if grant is False:
            raise _Revoked("Watch withdrawn")
        need(grant is True)
        now = self.clock()
        need(integer(now) and self.last <= now)
        self.last = now
        if self.start is None:
            self.start = now
        need(now <= self.start + 5000 and now + 600 <= self.until)
        return now

    def read(self, page, fetch):
        self.tick()
        response = fetch(page.path())
        self.tick()
        return page.body(*response)


def enroll(db, watch, page, *, marked, clock, permitted, fetch, digest=False):
    """Take a fresh public baseline. Invalid registrations raise and roll back.

    The host must explicitly approve the mode via permitted(marked) for a
    single offer or permitted(marked, digest=True) for a complete offer list.
    fetch(path) returns (merchant, path, fresh, Pages API record). Digest
    enrollment requires a complete, nonempty list with at most one matching
    code. Zero matching codes on that page is a valid baseline.
    """
    pin = _binding(watch, page, marked, digest)
    check = _Check(clock, permitted, marked, digest, watch.start, watch.until)
    need(not db.in_transaction and getattr(db, "autocommit", None) is not True)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE board(pin BLOB, baseline TEXT, last INTEGER, state TEXT)"
        )
        html = check.read(page, fetch)
        initial = None
        if digest:
            previous = _digest(html, watch, marked)
            matches = [
                offer.code
                for offer in previous.offers
                if (watch.item, watch.sku) in offer.items
            ]
            need(len(matches) <= 1)
            initial = matches[0] if matches else None
        elif html:
            board = b.parse(html)
            need(board.marked is marked)
            initial = board.code
        db.execute(
            "INSERT INTO board VALUES(?,?,?,'watching')", (pin, initial, check.tick())
        )


def _observe(check, watch, page, baseline, fetch, read_cart):
    html = check.read(page, fetch)
    if check.digest:
        latest = _digest(html, watch, check.marked)
        offer = latest.eligible(watch, check.last, marked=check.marked, permitted=True)
    elif not html:
        return "empty", None
    else:
        offer = b.find(watch, html, check.last, marked=check.marked, permitted=True)
    if offer is None:
        return "no_candidate", None
    code, end = offer["code"], offer["end"]
    if code == baseline:
        return "existing", None
    check.until = min(check.until, end * 1000)
    check.tick()
    response = read_cart(code.lower())
    check.tick()
    merchant, fresh, cart = response
    need(merchant == watch.merchant and fresh is True)
    total = delivered(watch.watch(code, end), cart)
    need(cart["items"][0]["type"] == "simple" and total <= watch.ceiling)
    check.tick()
    return "ready", {
        "sku": watch.sku,
        "coupon": code,
        "krw": total,
        "until": check.until,
    }


def wake(db, watch, page, *, marked, clock, permitted, fetch, read_cart, digest=False):
    """Return (state, candidate or None). All times use Unix milliseconds.

    read_cart(lowercase_code) returns (merchant, fresh, final Store API cart)
    from a separate synthetic guest. Failed checks can retry on a later wake
    with new evidence. Use the same digest and marked flags as at enrollment.
    An explicit False from permitted ends the watch.
    """
    pin = _binding(watch, page, marked, digest)
    need(not db.in_transaction and getattr(db, "autocommit", None) is not True)
    with db:
        db.execute("BEGIN IMMEDIATE")
        [(stored, baseline, last, state)] = db.execute("SELECT * FROM board")
        need(pin == stored and integer(last) and last >= watch.start)
        if state in ("spent", "revoked"):
            return state, None
        need(state == "watching")
        check = _Check(clock, permitted, marked, digest, last, watch.until)
        try:
            result = _observe(check, watch, page, baseline, fetch, read_cart)
        except _Revoked:
            result = "revoked", None
        except (*INVALID, OSError, OverflowError, RecursionError):
            result = "retry", None
        if result[0] in ("ready", "revoked"):
            state = "spent" if result[0] == "ready" else "revoked"
            baseline = None
        db.execute(
            "UPDATE board SET baseline=?, last=?, state=?",
            (baseline, check.last, state),
        )
    return result
