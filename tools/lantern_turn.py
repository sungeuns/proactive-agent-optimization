"""Bounded local returns for one coupon and one user's approved basket ranking.

One trusted private SQLite file per grant. The host authenticates responses,
runs the user's schedule, checks consent again at delivery and enforces expiry.
A claimed cart or interrupted callback cannot automatically run a second time.
"""

import json
from dataclasses import dataclass

from . import lantern_duet as t
from .lantern_cart import INVALID, integer, need
from .lantern_flock import _Check, _Denied, _read, _record, _seal


@dataclass(frozen=True)
class Grant:
    request: t.Request
    event: str
    wakes: int


def _guard(db, grant):
    need(type(grant) is Grant)
    t._guard(db, grant.request)
    need(grant.request.mode in ("html", "json"))
    need(grant.event in ("first", "better", "targets"))
    need(integer(grant.wakes) and 1 <= grant.wakes <= 8)


def _snapshot(grant, obj, codes):
    request = grant.request
    identity = {k: v for k, v in obj.items() if k not in ("scope", "limit")}
    if grant.event == "targets":
        identity["items"] = [row[:3] for row in identity["items"]]
    eligible = [
        i
        for i, choice in enumerate(request.choices)
        if any(
            b <= choice.ceiling for _, b in t.estimates(obj, choice.lines(request.plan))
        )
    ]
    return _seal(grant, identity).hex(), [bool(c) for c in codes], eligible


def _select(grant, baseline, obj, codes):
    original, targets, rank = json.loads(baseline)
    identity, members, eligible = _snapshot(grant, obj, codes)
    need(identity == original)
    if grant.event == "targets":
        return next((i for i in eligible if members[i] and not targets[i]), None)
    if not eligible:
        return None
    if grant.event == "first":
        return eligible[0] if rank is None else None
    return eligible[0] if rank is not None and eligible[0] < rank else None


def enroll(db, grant, *, clock, permitted, fetch):
    _guard(db, grant)
    request = grant.request
    plan = request.plan
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE ranked(pin BLOB,baseline TEXT,used INTEGER,last INTEGER,state TEXT)"
        )
        check = _Check(plan, clock, lambda _: permitted(grant), plan.watches[0].start)
        obj, codes = t._read(request, check, fetch)
        key, members, eligible = _snapshot(grant, obj, codes)
        baseline = json.dumps([key, members, next(iter(eligible), None)])
        db.execute(
            "INSERT INTO ranked VALUES(?,?,?,?,?)",
            _record(grant, baseline, 0, check.tick(), "active"),
        )


def wake(db, grant, *, clock, permitted, fetch, read_cart):
    """Claim one wake before I/O. Only a pre-cart miss can leave a future wake."""
    _guard(db, grant)
    with db:
        db.execute("BEGIN IMMEDIATE")
        baseline, used, last, state = _read(db, grant)
        if state != "active":
            need(state in ("closed", "revoked", "spent", "busy", "quoting"))
            return state, None
        need(integer(used) and used < grant.wakes and integer(last))
        used += 1
        state = "busy"
        db.execute(
            "UPDATE ranked SET pin=?,baseline=?,used=?,last=?,state=?",
            _record(grant, None, used, last, state),
        )
    request = grant.request
    plan = request.plan
    check = _Check(plan, clock, lambda _: permitted(grant), last)

    def save(next_state):
        nonlocal state, last
        retained = baseline if next_state == "active" else None
        with db:
            db.execute("BEGIN IMMEDIATE")
            need(_read(db, grant) == (None, used, last, state))
            state, last = next_state, check.last
            db.execute(
                "UPDATE ranked SET pin=?,baseline=?,used=?,last=?,state=?",
                _record(grant, retained, used, last, state),
            )

    status = "unchanged"
    try:
        obj, codes = t._read(request, check, fetch)
        rank = _select(grant, baseline, obj, codes)
        check.tick()
        if rank is not None:
            choice = request.choices[rank]
            lines = choice.lines(plan)
            watch = next(w for w in plan.watches if w.item == lines[0][0])
            policy = watch.watch(obj["code"], obj["end"])
            save("quoting")
            check.tick()
            merchant, fresh, before, after = read_cart(lines, obj["code"].lower())
            check.tick()
            need(merchant == watch.merchant and fresh is True and after is not None)
            base, total = t._verify(obj, lines, policy, before, after)
            need(total <= choice.ceiling)
            if t._read(request, check, fetch)[0] != obj:
                status = "changed"
            else:
                check.tick()
                save("spent")
                return "ready", {
                    "sku": t.caption(lines),
                    "coupon": obj["code"],
                    "krw": total,
                    "without": base,
                    "until": check.until,
                }
    except _Denied:
        save("revoked")
        return "revoked", None
    except (*INVALID, OSError, OverflowError, RecursionError):
        status = "unverified"
    save("active" if state == "busy" and used < grant.wakes else "closed")
    return status, None
