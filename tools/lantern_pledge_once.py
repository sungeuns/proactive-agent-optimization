"""One more permitted read of an existing guest cart in the private cap experiment."""

import re

from . import lantern_blend as blend
from .lantern_cart import integer, need
from .lantern_pledge import MARGIN, PRICE


def refresh(
    db,
    grant,
    *,
    candidate,
    expected_code,
    explicitly_unavailable,
    permitted,
    clock,
    read,
):
    """Consume the one lab retry, including on transport failure, before fetching.

    Trusted host binds this reader to the original private cart and validates its
    code, item identities, quantities, country and charge arithmetic on each read.
    """
    blend._guard(db, grant)
    with db:
        db.execute("BEGIN IMMEDIATE")
        baseline, used, last, state = blend.local._read(db, grant)
        need(baseline is None and used == 1 and state == "spent")
        db.execute(
            "CREATE TABLE IF NOT EXISTS pledge_visit (id INTEGER PRIMARY KEY CHECK(id=1))"
        )
        if db.execute("SELECT id FROM pledge_visit").fetchone():
            return "spent", None
        db.execute("INSERT INTO pledge_visit VALUES(1)")
    if explicitly_unavailable is not True or permitted() is not True:
        return "denied", None
    start = clock()
    need(
        integer(start)
        and last <= start
        and type(expected_code) is str
        and re.fullmatch(r"[A-Z]{4}[0-9]{4}", expected_code)
        and type(candidate) is dict
        and integer(candidate.get("until"))
        and integer(candidate.get("krw"))
        and integer(candidate.get("without"))
        and candidate
        == {
            "sku": "TEA-51×2 + TEA-52×1",
            "coupon": expected_code,
            "without": 312700,
            "krw": PRICE,
            "until": candidate["until"],
        }
    )
    if start + MARGIN > candidate["until"]:
        return "expired", None
    current = read()
    finish = clock()
    need(integer(finish) and start <= finish <= start + 5000)
    if permitted() is not True:
        return "denied", None
    if finish + MARGIN > candidate["until"]:
        return "expired", None
    if not integer(current) or current != PRICE:
        return "changed", None
    return "confirmed", finish


def allow(*, consent, finished, now, until, limit):
    if consent is not True or not all(integer(v) for v in (finished, now, until)):
        return False
    if limit is not None and (not integer(limit) or now - finished > limit):
        return False
    return finished <= now and now + MARGIN <= until
