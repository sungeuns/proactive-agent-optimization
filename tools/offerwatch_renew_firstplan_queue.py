"""Rank the next local cart read. No network, persisted state or display authority."""

import argparse
import json
import re
import sys

if __package__:
    from . import offerwatch_renew_firstplan as calendar
elif __file__.endswith("offerwatch_renew_firstplan_queue.py"):
    import offerwatch_renew_firstplan as calendar
else:
    import Plan as calendar

need = calendar.need


def choose(plan, store, now, watches, replies):
    """One zone and one public fixed discount, within a single check window."""
    need(type(store) is str and re.fullmatch(calendar.STORE, store))
    need(type(now) is int and 0 < now < 10**10)
    offer = calendar.current(plan, store, now) if plan is not None else None
    fallback = {"freeFrom": 0, "delivery": 0, "coupon": 0, "through": 0}
    unused = set(
        calendar.terms.shortlist(offer or fallback, now, watches, fallback=True)
    )
    need(type(replies) is list and len(replies) <= len(unused))
    paid_below = -1
    free_above = 10**11
    coupon = offer["coupon"] if offer and now <= offer["through"] else 0
    rate = None
    for r in replies:
        need(type(r) is dict and set(r) == {"index", "discount", "shipping"})
        need(all(type(x) is int and 0 <= x < 10**10 for x in r.values()))
        i = r["index"]
        need(i in unused)
        unused.remove(i)
        w = watches[i]
        need(r["discount"] <= w["price"] and (w["coupon"] or not r["discount"]))
        if w["coupon"] and r["discount"] < w["price"]:
            coupon = r["discount"]
        subtotal = w["price"] - r["discount"]
        if r["shipping"]:
            paid_below = max(paid_below, subtotal)
            rate = r["shipping"]
        else:
            free_above = min(free_above, subtotal)
    if not unused:
        return None

    def key(i):
        w = watches[i]
        subtotal = max(0, w["price"] - (coupon if w["coupon"] else 0))
        slack = w["limit"] - subtotal
        fits = slack >= 0
        # Conflicting zones or personal fees invalidate both inferred boundaries.
        consistent = paid_below < free_above
        seen_free = consistent and subtotal >= free_above
        seen_rate = consistent and rate is not None and slack >= rate
        predicted = bool(
            offer
            and (
                (subtotal >= offer["freeFrom"] and subtotal > paid_below)
                or (rate is None and slack >= offer["delivery"])
            )
        )
        tier = (
            0
            if fits and (seen_free or seen_rate)
            else 1
            if fits and predicted
            else 2
            if fits
            else 3
        )
        # A high subtotal tests a lower free threshold. After a paid high cart, try a larger allowance.
        explore_rate = tier >= 2 and rate is not None and subtotal <= paid_below
        return tier, -(slack if explore_rate else subtotal), -slack, i

    return min(unused, key=key)


def demo():
    t = 1900000000
    step = {"from": t, "freeFrom": 99000, "delivery": 5000, "coupon": 0, "through": 0}
    plan = {"store": "trial", "asof": t, "until": t + 60, "steps": [step]}
    watches = [
        {"price": p, "prior": p + 5000, "limit": p + extra, "coupon": False}
        for p, extra in ((104000, 0), (101000, 0), (90000, 3500))
    ]
    first = choose(plan, "trial", t, watches, [])
    return [
        first,
        choose(
            plan,
            "trial",
            t,
            watches,
            [{"index": first, "shipping": 3000, "discount": 0}],
        ),
    ]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("next", "demo"))
    a = p.parse_args()
    try:
        if a.action == "demo":
            result = demo()
        else:
            data = sys.stdin.buffer.read(calendar.LIMIT + 1)
            need(len(data) <= calendar.LIMIT)
            doc = json.loads(data, object_pairs_hook=calendar.terms.unique)
            need(set(doc) == {"plan", "store", "now", "watches", "replies"})
            result = {"next": choose(**doc)}
        print(json.dumps(result))
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise SystemExit("Hold. Check private inputs and public calendar.")
