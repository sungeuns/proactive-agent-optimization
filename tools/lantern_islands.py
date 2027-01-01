"""Offline returns to one trusted shop's component-filtered coupon page.

The host authenticates the origin and vouches for the renderer. Only that
renderer can establish that withheld offers share no products with the
visible ones. The warning itself proves nothing. Never apply this reader to
arbitrary HTML. Use a separate private single-writer SQLite file per watch.
"""

import hashlib

from . import lantern_board_digest as d
from . import lantern_board_watch as agent
from .lantern_cart import INVALID, integer, need

WARNING = "<p>일부 쿠폰 확인 보류 · 신규 등록 중지</p>\n"


def _canonical(html, *, returning):
    need(type(html) is str and 0 < len(html) <= 32768)
    if returning:
        html = html.removeprefix(WARNING)
    notices = d.parse(html)
    need(notices.render(public=True) == html)
    need(len({pid for o in notices.offers for pid, _ in o.items}) <= d.b.LIMIT)
    return notices


def _matches(notices, watch, marked):
    need(notices.offers[0].marked is marked)
    for offer in notices.offers:
        for pid, sku in offer.items:
            need((pid == watch.item) == (sku == watch.sku))
    return [o.code for o in notices.offers if (watch.item, watch.sku) in o.items]


def _initial(html, watch, marked):
    matches = _matches(_canonical(html, returning=False), watch, marked)
    need(len(matches) <= 1)
    return matches[0] if matches else None


def change(watch, before, after, now, *, marked, permitted):
    """Candidate from two fresh bodies of the same authenticated, approved page.

    True means explicit permission for partial returns in the requested mode.
    Use a complete enrollment body every time. Never advance it on a return.
    The caller must still check permission, a separate guest cart and time.
    """
    try:
        need(permitted is True and type(marked) is bool)
        baseline = _initial(before, watch, marked)
        latest = _canonical(after, returning=True)
        matches = _matches(latest, watch, marked)
        if len(matches) == 1 and matches[0] != baseline:
            return latest.eligible(watch, now, marked=marked, permitted=True)
    except (*INVALID, OSError, OverflowError, RecursionError):
        pass
    return None


def _pin(binding, baseline, state):
    # Distinct length from legacy pins. Detect accidental baseline loss even
    # when the SQL value changes to NULL, a valid no-match registration.
    # This is a local consistency check, not authentication of untrusted data.
    need(baseline is None or (type(baseline) is str and d.b.CODE.fullmatch(baseline)))
    need(state in ("watching", "spent", "revoked"))
    fields = f"{state}/{baseline or ''}".encode("ascii")
    return b"islands-v1:" + hashlib.sha256(binding + fields).digest()


def _consent(permitted):
    def ask(marked, *, digest):
        return permitted(marked, digest=digest, partial=True)

    return ask


class _ReturnCheck(agent._Check):
    def read(self, page, fetch):
        # Check identity, freshness, total length and consent before adapting
        # the return to the original watch's strict digest and cart checks.
        raw = super().read(page, fetch)
        _canonical(raw, returning=True)
        return raw.removeprefix(WARNING)


def enroll(db, watch, page, *, marked, clock, permitted, fetch, digest=True):
    """Register only from an intact complete digest. Reject partial registration.

    The host must approve permitted(marked, digest=True, partial=True) even
    though the first page is always complete. The old modes remain separate.
    """
    need(digest is True)
    binding = agent._binding(watch, page, marked, digest)
    check = agent._Check(
        clock, _consent(permitted), marked, True, watch.start, watch.until
    )
    need(not db.in_transaction and getattr(db, "autocommit", None) is not True)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE board(pin BLOB, baseline TEXT, last INTEGER, state TEXT)"
        )
        baseline = _initial(check.read(page, fetch), watch, marked)
        db.execute(
            "INSERT INTO board VALUES(?,?,?,'watching')",
            (_pin(binding, baseline, "watching"), baseline, check.tick()),
        )


def wake(db, watch, page, *, marked, clock, permitted, fetch, read_cart, digest=True):
    """Accept a complete or explicitly partial return, using the original pin.

    A failed check permits a later retry. An explicit denial ends the watch.
    As in the original agent, a successful handoff is spent before returning.
    A crash at that point can lose the handoff. No delivery service is included.
    """
    need(digest is True)
    binding = agent._binding(watch, page, marked, digest)
    need(not db.in_transaction and getattr(db, "autocommit", None) is not True)
    with db:
        db.execute("BEGIN IMMEDIATE")
        [(pin, baseline, last, state)] = db.execute("SELECT * FROM board")
        need(
            pin == _pin(binding, baseline, state)
            and integer(last)
            and last >= watch.start
        )
        if state in ("spent", "revoked"):
            return state, None
        check = _ReturnCheck(
            clock, _consent(permitted), marked, True, last, watch.until
        )
        try:
            result = agent._observe(check, watch, page, baseline, fetch, read_cart)
        except agent._Revoked:
            result = "revoked", None
        except (*INVALID, OSError, OverflowError, RecursionError):
            result = "retry", None
        if result[0] in ("ready", "revoked"):
            state = "spent" if result[0] == "ready" else "revoked"
            db.execute(
                "UPDATE board SET pin=?, baseline=NULL, last=?, state=?",
                (_pin(binding, None, state), check.last, state),
            )
        else:
            db.execute("UPDATE board SET last=?", (check.last,))
    return result
