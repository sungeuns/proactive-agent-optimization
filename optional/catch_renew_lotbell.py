"""Compare visible cart steps with independently computed final quantity eligibility."""

import gzip
import json
import sys
from collections import Counter, defaultdict

from tools import offerwatch_renew_lotbell as lot
from tools import offerwatch_renew_twinbell_choices as legacy

from . import catch_renew_lotbell_capture as capture
from . import catch_renew_rulebell as common
from . import catch_renew_twinbell as base
from .catch_renew_readycast import exact, need, old, stamps

PINS = {
    "grid": "be35cdaf3d8709ddab6100bf21bffbf8175a846b90274b8de699731764e0ad87",
    "mirror": "13f44be389d036b1c3437051a1d245cadcdded2025e163871f678e2f2c09b14b",
    "first": "2490b406012beeda86b9e67dc8d0cee0a23c9f3fe9a8bcade8c9b03d44cdfae7",
    "repeat": "9c233bc219c918601a809e90e246af9a50a2f2eee0b6d91a1ae6d5ae8923b4f0",
}
OUT = capture.ROOT / "results/measured/catch-renew-lotbell.json"
WATCH = common.PairWatch((2, 1), "lot-flat", "other")
SKUS = list(capture.SKUS)
LABELS = {
    "open": "1111",
    "cap3": "1110",
    "min3": "0111",
    "even": "1001",
    "triple": "0110",
    "four": "0001",
    "each2": "0001",
    "each1": "1000",
    "other": "1100",
}


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    decoded = gzip.decompress(raw)
    doc = json.loads(decoded, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == decoded)
    exact(doc["mode"], mode)
    return doc


def cart(b, order, price, reverse):
    exact(b["qty"], order)
    steps = b["steps"]
    need(1 <= len(steps) <= 2)
    actual = [0, 0]
    for pos, step in enumerate(steps):
        i = 1 - pos if reverse else pos
        exact(step["sku"], SKUS[i])
        if step["status"] == 201:
            need(step["error"] in (None, "lotbell_quantity", "lotbell_foreign"))
            actual[i] = order[i]
        else:
            exact(
                [step["status"], step["error"], pos + 1],
                [400, "woocommerce_rest_product_partially_out_of_stock", len(steps)],
            )
    exact(actual, b["actual"])
    need(len(steps) == 2 or steps[-1]["status"] == 400)
    need(b["errors"] in ([], ["lotbell_quantity"], ["lotbell_foreign"]))
    if steps[-1]["status"] == 201:
        code = steps[-1]["error"]
        exact(b["errors"], [code] if code else [])
    valid = actual == order and not b["errors"]
    shipping = 4000 if sum(actual) > 0 else 0
    total = sum(actual) * price + shipping
    exact(
        [b["valid"], b["shipping"], b["total"], b["cart"]],
        [valid, shipping, total, total if valid else None],
    )
    return valid


def shop(doc, experiment=capture):
    exact(doc["sources"], experiment.sources())
    mode = doc["mode"]
    reverse = capture.reverse(mode)
    setup = doc["setup"]
    ids = setup["ids"]
    exact(
        [setup["ready"], setup["reverse"], setup["version"]["woocommerce"]],
        [True, reverse, "11.4.1"],
    )
    need((ids["OW-Q"] > ids["OW-S"]) == reverse and len(set(ids.values())) == 3)
    plan = experiment.plan(mode)
    exact(doc["close"], {"closed": True, "counts": [0, 0, 0], "ticks": len(plan)})
    initial = doc["trial"]["stream"]["start"] if doc["trial"] else 0
    prev = initial
    result = []
    for index, ((step, req), row) in enumerate(zip(plan, doc["rows"], strict=True)):
        exact([row["step"], row["request"]], [step, req])
        n, h, pool, unit = req["stock"], req["hold"], req["pool"], req["unit"]
        r = row["store"]
        stamps(prev, row["ask"], r["before"], r["after"])
        if index:
            stamps(
                doc["rows"][index - 1]["store"]["after"] + step[2] * 1000, row["ask"]
            )
        for k in ("html", "api", "seller"):
            stamps(r["after"], r[k + "Start"], r[k + "End"])
        views = max(r[k + "End"] for k in ("html", "api", "seller"))
        parent = ids["OW-BED"]
        shared = pool == "shared"
        managers = [
            parent if shared else ids["OW-Q"],
            ids["OW-S"] if pool == "separate" else parent,
        ]
        held = [sum(h)] * 2 if shared else h
        available = [n - v for v in held]
        exact(
            [r["manager"], r["stock"], r["held"], r["free"], r["reservations"]],
            [managers, [n, n], held, available, sum(v > 0 for v in h)],
        )
        caps = base.public(r, ids, unit)
        rule = req["rule"]
        exact(caps, {"html": [n, n], "api": [x or n for x in available]})
        seller = r["seller"]
        exact(
            seller["variations"],
            [{"id": ids[sku], "parent_id": parent, "sku": sku} for sku in SKUS],
        )
        exact(
            seller["stock"],
            {
                "relation": "shared" if shared else "separate",
                "items": [
                    {"sku": sku, "unit": unit, "left": min(count, 4)}
                    for sku, count in zip(SKUS, available, strict=True)
                ],
            },
        )
        exact(seller["product"] is None, rule == "other")
        menu = lot.publish(seller, SKUS)
        exact(menu["units"], [None, None] if rule == "other" else [unit, unit])
        actual = {}
        for idx, (b, order) in enumerate(zip(r["carts"], req["orders"], strict=True)):
            stamps(views, b["cartStart"], b["cartEnd"], row["received"])
            if idx >= capture.store.twin.CARTS:
                stamps(
                    r["carts"][idx - capture.store.twin.CARTS]["cartEnd"],
                    b["cartStart"],
                )
            valid = cart(b, order, unit, reverse)
            a, s = order
            possible = (
                (a + s <= available[0]) if shared else common.fits(order, available)
            )
            allowed = LABELS[rule][capture.BOTH.index(tuple(order))] == "1"
            exact(valid, possible and allowed)
            actual[tuple(order)] = valid
            expected = None if rule == "other" else valid
            exact(lot.choose(menu, SKUS, a, s, 4000, 292000)["enough"], expected)
        prev = row["received"]
        result.append((req, r, caps, actual))
    if doc["trial"]:
        stamps(prev, doc["trial"]["stream"]["end"])
    return result


def closed(subset):
    return [
        code
        for code in lot.PAIRS
        if any(code[0] <= p[0] and code[1] <= p[1] for p in subset)
    ]


def grid(doc):
    need(doc["trial"] is None and doc["market"] is None)
    by_rule = {name: Counter() for name in capture.RULES}
    profiles = Counter()
    public = defaultdict(Counter)
    with_stock = defaultdict(Counter)
    siblings = defaultdict(Counter)
    rows = []
    paired = defaultdict(list)
    for req, r, caps, actual in shop(doc):
        rule = req["rule"]
        known = rule != "other"
        seller = r["seller"]
        menu = lot.publish(seller, SKUS)
        allowed = menu["allowed"]
        c = by_rule[rule]
        c["states"] += 1
        needs_lot = known and allowed not in legacy.ALLOWED
        c["beyondLegacyStates"] += needs_lot
        profiles["unknown" if not known else "+".join(allowed) or "none"] += 1
        signature = base.signature(r)
        outcomes = tuple(actual.values())
        identity = (req["pool"], req["stock"], tuple(req["hold"]))
        paired[identity].append((signature, outcomes, rule))
        checks = {key: b["cart"] for key, b in zip(lot.PAIRS, r["carts"], strict=True)}
        exact(
            lot.audit({"local": seller, "checks": checks}, SKUS, 4000),
            {
                "next": "shadow" if known else "review",
                "differences": [],
                "eligible": sum(outcomes),
            },
        )
        for i, (code, b) in enumerate(zip(lot.PAIRS, r["carts"], strict=True)):
            qty = tuple(b["qty"])
            ok = actual[qty]
            steps = b["steps"]
            c["requests"] += 1
            c["eligible"] += ok
            c["addSteps"] += len(steps)
            c["warningsAtFirstAdd"] += (
                steps[0]["status"] == 201 and steps[0]["error"] is not None
            )
            c["lostIfStopAtWarning"] += ok and steps[0]["error"] is not None
            c["falseIf201"] += not ok and all(x["status"] == 201 for x in steps)
            c["partial"] += 0 < sum(b["actual"]) < sum(qty)
            c["falseHtml"] += not ok and common.fits(qty, caps["html"])
            c["falseApi"] += not ok and common.fits(qty, caps["api"])
            c["falseStock"] += (
                not ok
                and lot.base.evaluate(seller["stock"], *qty, 4000, 1000000)["enough"]
            )
            c["legacyUnrepresentedOrders"] += ok and needs_lot
            c["falseIfShrink"] += known and not ok and code in closed(allowed or [])
            c["unsupported"] += not known
            c["lostOnReview"] += ok and not known
            price = sum(qty) * req["unit"] + 4000
            for budget in (price - 1, price, price + 1):
                check = lot.choose(menu, SKUS, *qty, 4000, budget)
                expected = (
                    {
                        "total": price,
                        "enough": ok,
                        "verdict": "short"
                        if not ok
                        else "over"
                        if price > budget
                        else "possible",
                    }
                    if known
                    else {"total": None, "enough": None, "verdict": "review"}
                )
                exact(check, expected)
                c["budgetCases"] += 1
            if known:
                public[signature, qty][ok] += 1
                with_stock[signature, identity, qty][ok] += 1
                siblings[signature, identity, qty, outcomes[:i] + outcomes[i + 1 :]][
                    ok
                ] += 1
            rows.append(
                [
                    *identity,
                    rule,
                    code,
                    ok,
                    allowed,
                    b["cart"],
                    steps[0]["status"] == 201 and bool(steps[0]["error"]),
                ]
            )
    masks = Counter()
    for group in paired.values():
        exact(len(group), len(capture.RULES))
        need(len({sig for sig, _, _ in group}) == 1)
        masks[str(len({mask for _, mask, rule in group if rule != "other"}))] += 1

    def add(names):
        total = Counter()
        for name in names:
            total.update(by_rule[name])
        return dict(total)

    return sorted(rows), {
        "rules": by_rule,
        "all": add(capture.RULES),
        "supported": add(capture.RULES[:-1]),
        "masks": dict(profiles),
        "distinctOutcomesPerState": dict(masks),
        "public": base.ambiguity(public),
        "withStock": base.ambiguity(with_stock),
        "otherThreeCarts": base.ambiguity(siblings),
    }


def trace(doc):
    records = shop(doc)
    transitions = Counter()
    for j in range(0, len(records), 5):
        _, start, turn, _, _ = records[j : j + 5]
        if (
            "other" not in (start[0]["rule"], turn[0]["rule"])
            and "-" in doc["rows"][j]["step"][0]
        ):
            same = base.signature(start[1]) == base.signature(turn[1])
            exact(same, True)
            changed = start[3][WATCH.qty] != turn[3][WATCH.qty]
            transitions["pairs"] += 1
            transitions["changed"] += changed
            transitions["new"] += changed and turn[3][WATCH.qty]
    cases, stats = common.timeline(doc, records, capture.CHANNELS, WATCH)
    return cases, stats | {"transitions": dict(transitions)}


def report():
    left, grid1 = grid(load("grid"))
    right, grid2 = grid(load("mirror"))
    exact([r[:-1] for r in left], [r[:-1] for r in right])
    for key in (
        "masks",
        "distinctOutcomesPerState",
        "public",
        "withStock",
        "otherThreeCarts",
    ):
        exact(grid1[key], grid2[key])
    for key in ("supported", "all"):
        for field in grid1[key]:
            if field not in (
                "addSteps",
                "warningsAtFirstAdd",
                "lostIfStopAtWarning",
                "partial",
            ):
                exact(grid1[key][field], grid2[key][field])
    a, first = trace(load("first"))
    b, second = trace(load("repeat"))
    main = [r for r in a + b if "-" in r["case"]]
    exact(len(main), 128)
    return {
        "grid": grid1,
        "mirror": grid2,
        "orderSensitiveWarnings": sum(
            x[-1] != y[-1] and x[5] for x, y in zip(left, right, strict=True)
        ),
        "sessions": [first, second],
        "screens": common.counts(a + b),
        "crossed": common.counts(main),
        "cases": a + b,
    }


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print(data["grid"]["all"])
    print(data["screens"])
