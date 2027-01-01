"""Replay only-on-unknown confirmation, including the absence of cart requests."""

import gzip
import json
import sys
from collections import Counter

from . import catch_renew_lotbell as main
from . import catch_renew_lotbell_pick as pick
from .catch_renew_readycast import exact, need, old, stamps

lab = pick.lab
PINS = {
    "first": "6022f70337c41ee72cc6c268c4e5d048200aea76bd8972f18364a76a9b619fa8",
    "repeat": "d959ec023e1426bb4a9f1217d1795ab4b0a926f48c6d5fa1509dd6dc739a5814",
}
OUT = main.OUT.with_name("catch-renew-lotbell-selective.json")


def load(mode):
    buf = pick.path(mode).read_bytes()
    exact(old.lab.digest(buf), PINS[mode])
    raw = gzip.decompress(buf)
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    exact(doc["mode"], mode)
    return doc


def inspect(doc):
    mode = doc["mode"]
    control = main.load(mode)
    reference = main.shop(control)
    exact(doc["sources"], pick.sources())
    exact(doc["setup"], control["setup"])
    exact(doc["close"], control["close"])
    live = lab.active(mode)
    need((doc["trial"] is not None) == live)
    previous = doc["trial"]["stream"]["start"] if live else 0
    counts = Counter()
    matched = []
    last_unknown = False
    for (req, other, caps, actual), row, (step, target) in zip(
        reference, doc["rows"], lab.plan(mode), strict=True
    ):
        exact([row["request"], row["step"], req], [target, step, target])
        r = row["store"]
        stamps(previous, row["ask"], r["before"], r["after"], row["received"])
        if matched:
            stamps(matched[-1][1]["after"] + 1000 * step[2], row["ask"])
        for k in ("manager", "stock", "held", "free", "reservations", "seller"):
            exact(r[k], other[k])
        exact(main.base.public(r, doc["setup"]["ids"], req["unit"]), caps)
        for k in ("html", "api", "seller"):
            stamps(r["after"], r[k + "Start"], r[k + "End"], row["received"])
        earliest = max(r[k + "End"] for k in ("html", "api", "seller"))
        data = lab.lot.publish(r["seller"], list(lab.SKUS))
        unknown = data["allowed"] is None
        counts["unknownStarts"] += unknown and not last_unknown
        last_unknown = unknown
        counts["states"] += 1
        counts["unknownStates"] += data["allowed"] is None
        for qty, cart, baseline in zip(
            req["orders"], r["carts"], other["carts"], strict=True
        ):
            budget = main.WATCH.low
            choice = lab.lot.choose(data, list(lab.SKUS), *qty, 4000, budget)
            if choice["enough"] is None:
                need(cart is not None)
                stamps(earliest, cart["cartStart"], cart["cartEnd"], row["received"])
                answer = main.cart(cart, qty, req["unit"], lab.reverse(mode))
                total = cart["cart"]
                counts["checks"] += 1
                counts["addSteps"] += len(cart["steps"])
                counts["verifiedEligible"] += answer
            else:
                need(cart is None)
                answer = choice["enough"]
                total = choice["total"] if answer else None
                counts["withoutCart"] += 1
            exact([answer, total], [actual[tuple(qty)], baseline["cart"]])
            low = sum(qty) * req["unit"] + 4000 <= budget
            passes = main.common.fits(qty, caps["api"])
            counts["requests"] += 1
            counts["referenceSteps"] += len(baseline["steps"])
            counts["inBudget"] += low
            counts["apiCandidates"] += low and passes
            counts["eligible"] += low and answer
            counts["lostByApi"] += low and answer and not passes
        previous = row["received"]
        matched.append((req, r, caps, actual))
    if live:
        stamps(previous, doc["trial"]["stream"]["end"])
    return matched, dict(counts)


def report():
    output = {}
    cases = []
    for mode in pick.MODES:
        doc = load(mode)
        matched, totals = inspect(doc)
        output[mode] = totals
        if lab.active(mode):
            rows, session = main.common.timeline(
                doc, matched, pick.CHANNELS, main.WATCH
            )
            output[mode]["session"] = session
            cases.extend(rows)
    output["screens"] = main.common.counts(cases)
    output["cases"] = cases
    return output


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print({k: v for k, v in data.items() if k != "cases"})
