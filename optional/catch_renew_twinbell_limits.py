"""Read back the held-out stock levels and the same catalog with a quantity cap."""

import gzip
import json
import sys
from collections import Counter

from tools import offerwatch_renew_twinbell as rules
from tools import offerwatch_renew_twinbell_choices as choices

from . import catch_renew_twinbell as base
from . import catch_renew_twinbell_limits_capture as lab
from .catch_renew_readycast import exact, need, old, stamps

PINS = {
    "open": "24b165430334fa1b53ec0d55f450760daaa97707ce23f27f15c657c7aa9524e6",
    "capped": "767d49b2a532c1cb9177f5453e532df755a0c534f0d3b526cd5962dd1514596f",
}
OUT = base.OUT.with_name("catch-renew-twinbell-limits.json")


def load(mode):
    buf = lab.path(mode).read_bytes()
    exact(old.lab.digest(buf), PINS[mode])
    raw = gzip.decompress(buf)
    data = json.loads(raw, object_pairs_hook=old.lab.unique)
    exact(data["mode"], mode)
    exact(data["sources"], lab.sources())
    need(old.lab.canonical(data) == raw)
    return data


def inspect(doc):
    from .catch_renew_twinbell_audit import public_prediction

    mode = doc["mode"]
    capped = mode == "capped"
    setup = doc["setup"]
    exact(
        [setup["ready"], setup["reverse"], setup["version"]["woocommerce"]],
        [True, False, "11.4.1"],
    )
    ids = setup["ids"]
    previous = None
    total = Counter()
    outcomes = []
    by_stock = {str(n): Counter() for n in (5, 6, 7)}
    for req, item in zip(lab.plan(), doc["rows"], strict=True):
        exact(req, item["request"])
        n, h, pool = req["stock"], req["hold"], req["pool"]
        r = item["store"]
        if previous:
            stamps(previous, r["before"])
        stamps(r["before"], r["after"])
        for k in ("html", "api", "seller"):
            stamps(r["after"], r[k + "Start"], r[k + "End"])
        earliest = max(r[k + "End"] for k in ("html", "api", "seller"))
        parent = ids["OW-BED"]
        owner = [
            parent if pool == "shared" else ids["OW-Q"],
            ids["OW-S"] if pool == "separate" else parent,
        ]
        held = [sum(h)] * 2 if pool == "shared" else h
        free = [n - v for v in held]
        exact(
            [r["manager"], r["held"], r["free"], r["stock"], r["reservations"]],
            [owner, held, free, [n, n], sum(v > 0 for v in h)],
        )
        hint = r["seller"]
        caps = base.public(r, ids, 96000)
        expected = [(x or n) for x in free]
        if capped:
            expected = [min(2, x) for x in expected]
        exact(caps, {"html": [n, n], "api": expected})
        expected_relation = (
            "unknown" if capped else ("shared" if pool == "shared" else "separate")
        )
        exact(hint["relation"], expected_relation)
        menu = choices.publish(hint)
        total["states"] += 1
        total["unknown"] += hint["relation"] == "unknown"
        for qty, b in zip(req["orders"], r["carts"], strict=True):
            stamps(earliest, b["cartStart"], b["cartEnd"])
            valid = base.validate_cart(b, qty, req["unit"], False)
            physical = (
                sum(qty) <= free[0]
                if pool == "shared"
                else all(q <= f for q, f in zip(qty, free, strict=True))
            )
            exact(valid, physical)
            outcomes.append(valid)
            prediction = public_prediction(caps["html"], caps["api"], qty)
            # Post-hoc counterfactual. Confirm every apparently sufficient pair
            # in one cart instead of using the maximum as evidence to notify.
            confirm = all(q <= x for q, x in zip(qty, caps["api"], strict=True))
            decision = rules.evaluate(hint, *qty, 4000, 150000000)["enough"]
            other = choices.choose(menu, list(lab.store.SKUS), *qty, 4000, 150000000)[
                "enough"
            ]
            exact(decision, other)
            for stats in (total, by_stock[str(n)]):
                stats["carts"] += 1
                stats["success"] += valid
                stats["verifyPublic"] += prediction is None
                stats["confirmCandidates"] += confirm
                stats["lostByPrefilter"] += valid and not confirm
                stats["falsePublic"] += prediction is True and not valid
                stats["missPublic"] += prediction is False and valid
                stats["verifySeller"] += decision is None
                stats["falseSeller"] += decision is True and not valid
                stats["missSeller"] += decision is False and valid
                stats["lostIfSilent"] += decision is None and valid
        previous = max(v["cartEnd"] for v in r["carts"])
    exact(doc["close"], {"closed": True, "counts": [0, 0, 0], "ticks": total["states"]})
    return outcomes, {
        "totals": dict(total),
        "byStock": {k: dict(v) for k, v in by_stock.items()},
    }


def report():
    one, plain = inspect(load("open"))
    two, capped = inspect(load("capped"))
    exact(one, two)
    return {"open": plain, "capped": capped}


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print({mode: r["totals"] for mode, r in data.items()})
