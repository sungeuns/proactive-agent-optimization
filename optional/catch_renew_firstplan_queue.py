"""Post-hoc adaptive ranking on two lab datasets and independent synthetic tariff draws."""

import json
import random
from collections import Counter
from hashlib import sha256

from tools import offerwatch_renew_firstplan_queue as queue

from . import catch_renew_firstinbox_store as carts
from . import catch_renew_firstplan as live

a = live.a
calendar = queue.calendar
need = calendar.need
PLAN = live.ROOT / "research/catch-renew-firstplan-queue-plan.ko.md"
OUT = live.ROOT / "results/catch-renew-firstplan-queue.json"
MODES = ("shelf", "closest", "highest", "probe", "blind", "only", "fill", "adaptive")


def score(mode, plan, now, watches, responses, truth, budget):
    """A response is consulted only after selecting the corresponding customer cart."""
    candidates = [i for i, w in enumerate(watches) if w["prior"] > w["limit"]]
    hits = {i for i in candidates if truth[i] <= watches[i]["limit"]}
    high = sorted(candidates, key=lambda i: -watches[i]["price"])
    order = candidates
    paid = mode in ("only", "fill", "adaptive")
    if mode in ("only", "fill"):
        order = calendar.checks(plan, "trial", now, watches, fallback=mode == "fill")[
            "check"
        ]
    elif mode == "closest":
        order = sorted(order, key=lambda i: watches[i]["prior"] - watches[i]["limit"])
    elif mode == "highest":
        order = high
    elif mode == "probe" and high:
        order = [high[-1]]
    calls = int(paid)
    replies = []
    correct = wrong = 0
    while calls < budget:
        if mode in ("adaptive", "blind"):
            i = queue.choose(plan if paid else None, "trial", now, watches, replies)
            if i is None:
                break
        elif len(replies) < len(order):
            i = order[len(replies)]
        else:
            break
        values = responses[i]
        calls += len(values)
        if calls > budget:
            calls = budget
            break
        p, d, fee, amount, errors = values[-1]
        need(not errors and p == watches[i]["price"] and amount == p - d + fee)
        if amount <= watches[i]["limit"]:
            if i in hits and amount == truth[i]:
                correct += 1
            else:
                wrong += 1
        replies.append({"index": i, "discount": d, "shipping": fee})
        if mode == "probe" and len(replies) == 1:
            order += sorted(
                high[:-1], key=lambda j: watches[j]["price"] + fee > watches[j]["limit"]
            )
    need(not wrong and calls <= budget and correct <= len(hits))
    return {
        "opportunities": len(hits),
        "correct": correct,
        "wrong": wrong,
        "calls": calls,
        "ceiling": min(len(hits), budget - int(paid)),
    }


def pool():
    return {m: Counter() for m in MODES}


def add(group, plan, now, watches, replies, truth, budget):
    for mode in MODES:
        group[mode].update(score(mode, plan, now, watches, replies, truth, budget))


def historical():
    groups = {k: pool() for k in ("lag", "announced")}
    stores = json.loads(carts.RAW.read_bytes())
    for store, zone in zip(stores, carts.ZONES, strict=True):
        carts.validate(store, zone)
        for k in range(1, 8):
            old, new = store["frames"][k - 1 : k + 1]
            prior = {r[0]: carts.quote(r) for r in old["fresh" if k > 1 else "prime"]}
            truth = {r[0]: carts.quote(r) for r in new["fresh"]}
            seen = new["return"]
            private = []
            for r in seen:
                i = r[0]
                price = new["public"]["prices"][i % 10]
                private.append(
                    {
                        "price": price,
                        "prior": prior[i],
                        "limit": price,
                        "coupon": i >= 10,
                    }
                )
            start = old["public"]["at"]
            now = new["public"]["at"]
            need(start < now)

            def step(row):
                frame = row["public"]
                return {
                    "from": frame["at"],
                    **dict(zip(calendar.terms.FIELDS, frame["terms"], strict=True)),
                }

            for mode, results in groups.items():
                doc = {
                    "store": "trial",
                    "asof": start,
                    "until": now + 60,
                    "steps": [step(old)] + ([step(new)] if mode == "announced" else []),
                }
                add(
                    results,
                    doc,
                    now,
                    private,
                    [r[-1] for r in seen],
                    [truth[r[0]] for r in seen],
                    6,
                )
    return groups


def observed():
    groups = {k: pool() for k in ["all", *a.CASES]}
    for n, shop in enumerate(json.loads(live.RAW.read_bytes())["stores"]):
        for row in shop["trials"]:
            offer = live.reads(row)["json"]
            private = a.watches(row["old"])
            values = [r[-1] for r in row["truth"]]
            if n:
                private.reverse()
                values.reverse()
            for key in ("all", row["case"]):
                add(
                    groups[key],
                    offer,
                    row["edge"],
                    private,
                    values,
                    [v[0][3] for v in values],
                    4,
                )
    return groups


def random_cases():
    now = 1900000000
    result = {}
    for size in (10, 50, 100):
        rng = random.Random(360000 + size)
        groups = {k: pool() for k in ("correct", "replaced", "individual")}
        for _ in range(128):

            def random_rule(draw=rng):
                coupon = draw.choice((0, 1000, 2000, 3000, 4000))
                return {
                    "from": now,
                    "coupon": coupon,
                    "through": now + 30 if coupon else 0,
                    "freeFrom": draw.randrange(86, 115) * 1000,
                    "delivery": draw.randrange(4, 17) * 500,
                }

            actual = random_rule()
            other = random_rule()
            while actual == other:
                other = random_rule()
            watches = []
            for _j in range(size):
                price = rng.randint(70000, 110000)
                watches.append(
                    {
                        "price": price,
                        "prior": price + 8000,
                        "limit": price + rng.randint(0, 4500),
                        "coupon": bool(rng.getrandbits(1)),
                    }
                )
            supplements = [rng.choice([0, 0, 0, 2000, 4000]) for _j in range(size)]
            for mode, group in groups.items():
                replies = []
                for w, extra in zip(watches, supplements, strict=True):
                    price = w["price"]
                    d = actual["coupon"] if w["coupon"] else 0
                    fee = 0 if price - d >= actual["freeFrom"] else actual["delivery"]
                    if mode == "individual":
                        fee += extra
                    replies.append([[price, d, fee, price - d + fee, []]])
                doc = {
                    "store": "trial",
                    "asof": now,
                    "until": now + 60,
                    "steps": [other if mode == "replaced" else actual],
                }
                add(group, doc, now, watches, replies, [r[0][3] for r in replies], 4)
        result[str(size)] = groups
    return result


def replay():
    live.check()
    return {
        "inputs": {
            str(p.relative_to(live.ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in (PLAN, live.RAW, carts.RAW)
        },
        "previous": historical(),
        "current": observed(),
        "synthetic": random_cases(),
    }


def check():
    data = replay()
    need(json.loads(OUT.read_bytes()) == data)
    return data


if __name__ == "__main__":
    print(json.dumps(check()["current"]["all"]))
