"""Research reader for one private 2+1 request and one merchant coupon.

The owner explicitly authorizes *all* ordered pairs of different products
in their list. Compare the two-unit flavor first, then the one-unit flavor.
The host authenticates the merchant, protects local state, wakes the agent
and rechecks authority at display time. No background jobs or delivery here.
"""

import json
from dataclasses import dataclass

from . import lantern_duet as t
from . import lantern_flock as local
from .lantern_cart import INVALID, integer, need


@dataclass(frozen=True)
class Grant:
    plan: local.Plan
    mode: str
    event: str
    wakes: int


def _guard(db, grant):
    need(type(grant) is Grant)
    plan = grant.plan
    local._validate(db, plan)
    need(
        grant.mode in ("html", "json", "scope")
        and plan.marked is (grant.mode == "json")
    )
    need(grant.event in ("first", "better"))
    need(integer(grant.wakes) and 1 <= grant.wakes <= 8)
    need(len(plan.watches) >= 2 and plan.carts == 1)
    need(
        plan.watches[0].country == "KR" and len({w.ceiling for w in plan.watches}) == 1
    )


def _read(grant, check, fetch):
    page = grant.plan.page
    check.tick()
    response = fetch(page.path())
    check.tick()
    offer = t.parse(page.body(*response), grant.mode)
    check.until = min(check.until, offer["end"] * 1000)
    indexed = {i: s for i, s, _, _ in offer["items"]}
    need(all(indexed[w.item] == w.sku for w in grant.plan.watches))
    check.tick()
    return offer


def _key(grant, offer):
    # Only membership, mixing permission and the unit cap can change.
    stable = offer.copy()
    stable.pop("limit", None)
    stable.pop("scope")
    stable["items"] = [row[:3] for row in offer["items"]]
    return local._seal(grant, stable).hex()


def best(plan, offer, limit):
    """Return preference indices or None, in linear time.

    For each first flavor, feasibility needs only the cheapest *different*
    second flavor. Once a feasible first flavor is found, scan the list in
    the owner's order for its best affordable partner. No per-pair quotes.
    """
    if offer["scope"] != "pool":
        return None
    prices = {i: p for i, _, p, active in offer["items"] if active}
    available = [
        (i, prices[w.item]) for i, w in enumerate(plan.watches) if w.item in prices
    ]
    if len(available) < 2:
        return None
    bound = plan.watches[0].ceiling + offer["discount"] * (limit or 3)
    cheapest = min(available, key=lambda z: z[1])
    other = min(price for j, price in available if j != cheapest[0])
    for i, price in available:
        remaining = bound - 2 * price
        if remaining >= (other if i == cheapest[0] else cheapest[1]):
            return i, next(j for j, p in available if i != j and p <= remaining)
    return None


def bounds(grant, offer):
    optimistic = best(grant.plan, offer, offer.get("limit", 0))
    certain = optimistic if "limit" in offer else best(grant.plan, offer, 2)
    return optimistic, certain


def lines(plan, indices):
    a, b = (plan.watches[i] for i in indices)
    return tuple(sorted(((a.item, a.sku, 2), (b.item, b.sku, 1))))


def enroll(db, grant, *, clock, permitted, fetch):
    _guard(db, grant)
    plan = grant.plan
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE ranked(pin BLOB,baseline TEXT,used INTEGER,last INTEGER,state TEXT)"
        )
        check = local._Check(
            plan, clock, lambda _: permitted(grant), plan.watches[0].start
        )
        offer = _read(grant, check, fetch)
        baseline = json.dumps([_key(grant, offer), *bounds(grant, offer)])
        db.execute(
            "INSERT INTO ranked VALUES(?,?,?,?,?)",
            local._record(grant, baseline, 0, check.tick(), "active"),
        )


def _choose(grant, baseline, offer):
    key, possible, certain = json.loads(baseline)
    need(key == _key(grant, offer))
    rank = best(grant.plan, offer, offer.get("limit", 0))
    if rank is None:
        return None
    if grant.event == "first":
        return rank if possible is None else None
    return rank if certain is not None and rank < tuple(possible) else None


def wake(db, grant, *, clock, permitted, fetch, read_cart):
    """Consume a return before any I/O and a single lifetime quote before cart I/O."""
    _guard(db, grant)
    with db:
        db.execute("BEGIN IMMEDIATE")
        baseline, used, last, state = local._read(db, grant)
        if state != "active":
            need(state in ("busy", "quoting", "closed", "spent", "revoked"))
            return state, None
        need(integer(used) and used < grant.wakes and integer(last))
        used += 1
        state = "busy"
        db.execute(
            "UPDATE ranked SET pin=?,baseline=?,used=?,last=?,state=?",
            local._record(grant, None, used, last, state),
        )
    plan = grant.plan
    check = local._Check(plan, clock, lambda _: permitted(grant), last)

    def save(next_state):
        nonlocal state, last
        with db:
            db.execute("BEGIN IMMEDIATE")
            need(local._read(db, grant) == (None, used, last, state))
            state, last = next_state, check.last
            retained = baseline if state == "active" else None
            db.execute(
                "UPDATE ranked SET pin=?,baseline=?,used=?,last=?,state=?",
                local._record(grant, retained, used, last, state),
            )

    status = "unchanged"
    try:
        offer = _read(grant, check, fetch)
        rank = _choose(grant, baseline, offer)
        check.tick()
        if rank is not None:
            basket = lines(plan, rank)
            w = next(w for w in plan.watches if w.item == basket[0][0])
            policy = w.watch(offer["code"], offer["end"])
            save("quoting")
            check.tick()
            merchant, fresh, before, after = read_cart(basket, offer["code"].lower())
            check.tick()
            need(merchant == w.merchant and fresh is True and after is not None)
            base, total = t._verify(offer, basket, policy, before, after)
            if total > w.ceiling:
                status = "over_budget"
            elif _read(grant, check, fetch) != offer:
                status = "changed"
            else:
                check.tick()
                save("spent")
                return "ready", {
                    "sku": t.caption(basket),
                    "coupon": offer["code"],
                    "krw": total,
                    "without": base,
                    "until": check.until,
                }
    except local._Denied:
        save("revoked")
        return "revoked", None
    except (*INVALID, OSError, OverflowError, RecursionError):
        status = "unverified"
    save("active" if state == "busy" and used < grant.wakes else "closed")
    return status, None
