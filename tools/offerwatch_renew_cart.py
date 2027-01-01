"""Pre-screen an offline, single-item KRW guest basket. Every survivor still needs a cart."""

from . import offerwatch_renew_digest as digest

check = digest.check
VERSION = "kr-single-1"


def candidate_checks(
    envelope, sample, watches, now, until, consent, limit, applicable, *, store
):
    check(type(envelope) is list and len(envelope) == 3)
    kind, body, hints = envelope
    check(kind == VERSION and type(applicable) is bool)
    check(type(hints) is list and type(limit) is int and 1 <= limit <= 100)
    decision = digest.review(
        digest.encode(body),
        store=store,
        sample=sample,
        watches=watches,
        now=now,
        until=until,
        consent=consent,
        limit=100,
    )
    # The fee list is ordered by the same checkable SKU rows in the same snapshot.
    check(len(body[4]) == len(hints))
    charges = {}
    for row, hint in zip(body[4], hints, strict=True):
        check(hint is None or type(hint) is int and 0 <= hint < 10**11)
        if hint is not None and applicable:
            charges[row[0]] = row[2] + hint
    keep, excluded = [], []
    for key in decision["check"]:
        if key in charges and charges[key] > watches[key][1]:
            excluded.append(key)
        else:
            keep.append(key)
    return {
        "check": keep[:limit],
        "deferred": keep[limit:],
        "above_cap": excluded,
        "sent": 0,
        "orders": 0,
    }
