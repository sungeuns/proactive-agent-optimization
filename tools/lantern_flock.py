"""Offline, single-device research reader for one ranked substitution request.

One private SQLite file per plan, one trusted writer. Host supplies the exact
user order and authenticates the shop and the page. Never accept a seller's
order of preference. No automatic recovery from a crash during a callback.
"""

import hashlib
import json
from dataclasses import astuple, dataclass

from . import lantern_board_watch as board
from . import lantern_islands as islands
from .lantern_cart import INVALID, delivered, integer, need


@dataclass(frozen=True)
class Plan:
    page: board.b.Page
    watches: tuple
    marked: bool
    carts: int

    def validate(self):
        need(type(self.watches) is tuple and 1 <= len(self.watches) <= 100)
        need(integer(self.carts) and 1 <= self.carts <= 100)
        first = self.watches[0]
        ids, skus = set(), set()
        for w in self.watches:
            board._binding(w, self.page, self.marked, True)
            need(
                (w.country, w.region, w.postcode, w.start, w.until)
                == (
                    first.country,
                    first.region,
                    first.postcode,
                    first.start,
                    first.until,
                )
            )
            need(w.item not in ids and w.sku not in skus)
            ids.add(w.item)
            skus.add(w.sku)


def _choices(plan, response):
    page = plan.page
    raw = page.body(*response)
    notices = islands._canonical(raw, returning=False)
    need(notices.offers[0].marked is plan.marked)
    ids = {w.item: w.sku for w in plan.watches}
    skus = {sku: pid for pid, sku in ids.items()}
    hits = {pid: [] for pid in ids}
    for offer in notices.offers:
        for pid, sku in offer.items:
            need(ids.get(pid, sku) == sku and skus.get(sku, pid) == pid)
            if pid in hits:
                hits[pid].append(offer)
    return tuple(hits[w.item] for w in plan.watches)


def _seal(plan, record):
    # Detect accidental mismatches. The file and the host must both be trusted.
    return hashlib.sha256(
        json.dumps([astuple(plan), record], separators=(",", ":")).encode()
    ).digest()


def _record(plan, baseline, used, last, state):
    row = (baseline, used, last, state)
    return (_seal(plan, row), *row)


def _read(db, plan):
    [(pin, *row)] = db.execute("SELECT pin,baseline,used,last,state FROM ranked")
    need(pin == _seal(plan, row))
    return tuple(row)


class _Denied(ValueError):
    pass


class _Check:
    def __init__(self, plan, clock, permitted, last):
        self.plan = plan
        self.clock = clock
        self.permitted = permitted
        self.last = last
        self.start = None
        self.until = plan.watches[0].until

    def tick(self):
        grant = self.permitted(self.plan)
        if grant is False:
            raise _Denied("Withdrawn")
        need(grant is True)
        now = self.clock()
        need(integer(now) and self.last <= now)
        self.last = now
        if self.start is None:
            self.start = now
        need(now <= self.start + 5000 and now + 600 <= self.until)
        return now

    def read(self, fetch):
        self.tick()
        response = fetch(self.plan.page.path())
        self.tick()
        hits = _choices(self.plan, response)
        self.tick()
        return hits


def _validate(db, plan):
    need(
        type(plan) is Plan
        and not db.in_transaction
        and getattr(db, "autocommit", None) is not True
    )
    plan.validate()


def enroll(db, plan, *, clock, permitted, fetch):
    """Require one complete, unambiguous baseline and explicit consent to the whole plan."""
    _validate(db, plan)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE ranked(pin BLOB,baseline TEXT,used INTEGER,last INTEGER,state TEXT)"
        )
        check = _Check(plan, clock, permitted, plan.watches[0].start)
        hits = check.read(fetch)
        need(all(len(v) <= 1 for v in hits))
        initial = json.dumps([v[0].code if v else None for v in hits])
        db.execute(
            "INSERT INTO ranked VALUES(?,?,?,?,?)",
            _record(plan, initial, 0, check.tick(), "active"),
        )


def wake(db, plan, *, clock, permitted, fetch, read_cart):
    """Return one newly eligible option in the owner's order, never the cheapest by inference.

    A complete page is required. An ambiguous or invalid higher priority
    option prevents fallback. Only a verified over-budget cart lets us
    continue past a new matching code. Charge each attempt before starting.
    A crash leaves 'busy' until manual review, including a crash after a
    successful quote. A committed handoff can still be lost before display.
    """
    _validate(db, plan)
    with db:
        db.execute("BEGIN IMMEDIATE")
        initial, used, last, state = _read(db, plan)
        if state in ("revoked", "spent", "busy", "exhausted"):
            return state, None
        need(state == "active" and integer(used) and used < plan.carts)
        baseline = json.loads(initial)
        need(type(baseline) is list and len(baseline) == len(plan.watches))
        check = _Check(plan, clock, permitted, last)
        db.execute(
            "UPDATE ranked SET pin=?,state='busy'",
            (_record(plan, initial, used, last, "busy")[0],),
        )

    def save(status):
        kept = initial if status in ("active", "busy") else None
        with db:
            db.execute("BEGIN IMMEDIATE")
            prior = _read(db, plan)
            need(
                prior[0] == initial
                and prior[3] == "busy"
                and prior[1] <= used
                and prior[2] <= check.last
            )
            db.execute(
                "UPDATE ranked SET pin=?,baseline=?,used=?,last=?,state=?",
                _record(plan, kept, used, check.last, status),
            )

    result = "no_candidate"
    try:
        hits = check.read(fetch)
        for w, old, offers in zip(plan.watches, baseline, hits, strict=True):
            need(len(offers) <= 1)
            if not offers or offers[0].code == old:
                continue
            offer = offers[0]
            check.until = min(w.until, offer.end * 1000)
            check.tick()
            if used >= plan.carts:
                break
            used += 1
            save("busy")
            check.tick()
            response = read_cart(w, offer.code.lower())
            check.tick()
            merchant, fresh, cart = response
            need(merchant == w.merchant and fresh is True)
            total = delivered(w.watch(offer.code, offer.end), cart)
            need(cart["items"][0]["type"] == "simple")
            check.tick()
            if total <= w.ceiling:
                save("spent")
                return "ready", {
                    "sku": w.sku,
                    "coupon": offer.code,
                    "krw": total,
                    "until": check.until,
                }
            result = "over_budget"
            if used == plan.carts:
                break
            check.until = w.until
        check.tick()
    except _Denied:
        save("revoked")
        return "revoked", None
    except (*INVALID, OSError, OverflowError, RecursionError):
        result = "retry"
    if used >= plan.carts:
        save("exhausted")
        return "exhausted", None
    save("active")
    return result, None
