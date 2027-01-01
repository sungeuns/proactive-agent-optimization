"""Check two isolated real-time WooCommerce runs. No store, PHP, or timer needed."""

import json
from collections import Counter
from hashlib import sha256
from itertools import product

from . import catch_renew_rechecktime_woo_capture as capture
from . import catch_renew_rechecktime_woo_cases as cases
from .catch_renew_shelfstart_woo import HELD, VERSIONS, check, same

ARCHIVE = "7aec55b152c43f17e5832c174b507f2a413d6d5bed7b7a15407a28ab18d5fd02"
PHASES = cases.PHASES
PAIRS = tuple(product(cases.SKUS, cases.QUANTITIES))
CHANGED = {"extend": {"OW-E", "OW-F"}, "rebook": {"OW-F", "OW-G"}}
PENDING_EVENTS = {
    "extension": ("extend", "OW-E"),
    "release": ("extend", "OW-F"),
    "replacement": ("rebook", "OW-F"),
}
REPLAYS = {
    "earliest": ("earliest", False, False),
    "estimate": ("estimate", False, False),
    "earliestWithEvents": ("earliest", True, False),
    "estimateWithEvents": ("estimate", True, False),
    "screenAfterEventOrTimer": ("estimate", True, True),
}
STARTS = {"initial": 0, "extend": 25, "rebook": 43, **cases.DUE}


def read():
    raw = capture.OUT.read_bytes()
    check(sha256(raw).hexdigest() == ARCHIVE, "recheck-time archive")
    return json.loads(raw)


def remaining(sku, at, due):
    # At 'at', only already observed changes are known. Ignore later changes
    # when predicting 'due', then recalculate independently on the next visit.
    stock = 2 if sku == "OW-H" else 3
    holds = [
        (q, "first" if minutes == 1 else "last")
        for q, minutes in cases.HOLDS.get(sku, [])
    ]
    if at >= 1 and sku == "OW-E":
        holds = [(3, "renewed")]
    if at >= 1 and sku == "OW-F":
        holds = [(1, "first")]
        if at >= 2:
            holds.append((2, "new"))
    if at >= 2 and sku == "OW-G":
        holds.append((3, "new"))
    return stock - sum(q for q, name in holds if PHASES.index(name) > due)


def expected(sku, index):
    # Exhaustively test the current and future sample slots, including the
    # deliberately non-expiry writes, without using implementation timers.
    free = [remaining(sku, index, i) for i in range(index, len(PHASES))]
    earliest = next(
        (PHASES[index + i] for i, v in enumerate(free) if v > free[0]), None
    )
    waits = [
        next(
            (
                "now" if i == 0 else PHASES[index + i]
                for i, n in enumerate(free)
                if n >= q
            ),
            None,
        )
        for q in cases.QUANTITIES
    ]
    # This Woo release can fall back to a product limit when remaining is zero.
    maximum = free[0] or (2 if sku == "OW-H" else 3)
    return {
        "listing": [True, [q <= maximum for q in cases.QUANTITIES]],
        "earliest": earliest,
        "estimate": waits,
    }


def exact(obj, keys):
    same(sorted(obj), sorted(keys), "unexpected fields")


def positive(value):
    return type(value) is int and value > 0


def receipt(cart, pair, sample):
    exact(cart, ("sku", "requested", "begin", "end", "cartMs", "receipt"))
    _, q = pair
    same([cart["sku"], cart["requested"]], list(pair), "cart scope")
    start, end = cart["begin"], cart["end"]
    check(
        all(positive(x) for x in (cart["cartMs"], start, end))
        and sample["observed"] <= start < end <= sample["end"]
        and cart["cartMs"] <= end - start + 1,
        "cart duration",
    )
    r = cart["receipt"]
    if r["status"] == 400:
        same(r, {"status": 400, "error": HELD}, "stock refusal")
        return False
    same(
        r,
        {
            "status": 201,
            "unit": 96000 * q,
            "shipping": 4000,
            "fee": 0,
            "total": 96000 * q + 4000,
        },
        "fresh cart",
    )
    return True


def validate(shop, repeat):
    exact(shop, ("versions", "zone", "controls", "samples", "cleanup", "close"))
    same(shop["versions"], VERSIONS, "versions")
    same(shop["zone"], cases.ZONES[repeat], "zone")
    same(
        shop["controls"],
        {"bad": 8, "mismatch": [None] * 3},
        "invalid and inconsistent holds",
    )
    same([shop["cleanup"], shop["close"]], [[2, 2, 0], [0, 0, 0]], "cleanup")
    previous = -1
    traces = []
    for i, (phase, sample) in enumerate(zip(PHASES, shop["samples"], strict=True)):
        exact(sample, ("phase", "before", "observed", "probe", "carts", "end"))
        same(sample["phase"], phase, "phase")
        before, observed, end = sample["before"], sample["observed"], sample["end"]
        check(
            all(positive(v) for v in (before, observed, end))
            and previous < before < observed < end,
            "clock order",
        )
        check(
            STARTS[phase] * 1000 <= before < (STARTS[phase] + 6) * 1000, "planned check"
        )
        if i + 1 < len(PHASES):
            check(end < STARTS[PHASES[i + 1]] * 1000, "no cart across phases")
        previous = end
        probe = sample["probe"]
        exact(probe, ("listing", "estimate", "earliest"))
        for name, section in probe.items():
            exact(section, ("rows", "queries", "ns"))
            check(
                positive(section["ns"])
                and positive(section["queries"])
                and section["ns"] <= (observed - before + 1) * 1_000_000,
                "query timing",
            )
            same(section["rows"], {k: expected(k, i)[name] for k in cases.SKUS}, name)
        carts = {}
        for pair, cart in zip(
            PAIRS[:: -1 if repeat else 1], sample["carts"], strict=True
        ):
            carts[pair] = receipt(cart, pair, sample)
        traces.append(carts)
    return traces


def predicted(sample, pair, method):
    sku, q = pair
    rows = sample["probe"][method]["rows"]
    return rows[sku] if method == "earliest" else rows[sku][q - 1]


def score_timing(samples, truth, origin, method, *, quantity=None):
    # Only count pairs initially refused and later accepted in the same store.
    c = Counter(targets=0, first=0, early=0, late=0, denied=0, unscheduled=0, never=0)
    for pair in PAIRS:
        if (quantity is not None and pair[1] != quantity) or truth[origin][pair]:
            continue
        when = next(
            (i for i in range(origin + 1, len(samples)) if truth[i][pair]), None
        )
        if when is None:
            c["never"] += 1
            continue
        c["targets"] += 1
        due = predicted(samples[origin], pair, method)
        if due is None:
            c["unscheduled"] += 1
            continue
        index = PHASES.index(due)
        check(index > origin, "future recheck")
        c["first" if index == when else "early" if index < when else "late"] += 1
        c["denied"] += int(not truth[index][pair])
    return c


def replay(samples, truth, method, on_change, screen, *, lost=()):
    """Hypothetical queue on the recorded slots. No use of future cart results."""
    counts = Counter(
        found=0, first=0, checks=0, changed=0, carts=0, denied=0, noTimer=0, cartMs=0
    )
    costs = [
        {(c["sku"], c["requested"]): c["cartMs"] for c in sample["carts"]}
        for sample in samples
    ]
    product_times = set()
    for pair in PAIRS:
        if truth[0][pair]:
            continue
        due = predicted(samples[0], pair, method)
        if due is None:
            counts["noTimer"] += 1
        for i, phase in enumerate(PHASES[1:], 1):
            changed = (
                on_change
                and pair[0] in CHANGED.get(phase, set())
                and (phase, pair[0]) not in lost
            )
            if not changed and due != phase:
                continue
            counts["changed"] += int(changed)
            counts["checks"] += 1
            product_times.add((phase, pair[0]))
            due = predicted(samples[i], pair, method)
            if screen and due != "now":
                continue
            counts["carts"] += 1
            counts["cartMs"] += costs[i][pair]
            if truth[i][pair]:
                counts["found"] += 1
                counts["first"] += int(not any(t[pair] for t in truth[1:i]))
                break
            counts["denied"] += 1
    counts["productTimes"] = len(product_times)
    return counts


def audit(data):
    exact(data, ("sources", "shops"))
    same(data["sources"], capture.sources(), "input drift")
    methods = ("earliest", "estimate")
    costs = {name: Counter() for name in ("listing", *methods)}
    decisions = {
        name: Counter(tp=0, fp=0, tn=0, fn=0) for name in ("flags", "maximum", "now")
    }
    timing = {
        phase: {method: Counter() for method in methods}
        for phase in ("initial", "rebook")
    }
    queue = {key: Counter() for key in REPLAYS}
    omissions = {}
    by_quantity = {q: {m: Counter() for m in methods} for q in cases.QUANTITIES}
    accepted = Counter()
    for rep, shop in zip(range(2), data["shops"], strict=True):
        truth = validate(shop, rep)
        samples = shop["samples"]
        for sample, actual in zip(samples, truth, strict=True):
            for k, cost in costs.items():
                obs = sample["probe"][k]
                cost.update(calls=1, ns=obs["ns"], queries=obs["queries"])
            for pair, ok in actual.items():
                sku, q = pair
                accepted[sample["phase"]] += int(ok)
                listing = sample["probe"]["listing"]["rows"][sku]
                answers = (
                    listing[0],
                    listing[1][q - 1],
                    predicted(sample, pair, "estimate") == "now",
                )
                for counts, claim in zip(decisions.values(), answers, strict=True):
                    if ok:
                        counts["tp" if claim else "fn"] += 1
                    else:
                        counts["fp" if claim else "tn"] += 1
        for phase, totals in timing.items():
            for method, c in totals.items():
                c.update(score_timing(samples, truth, PHASES.index(phase), method))
        for q, totals in by_quantity.items():
            for method, c in totals.items():
                grouped = score_timing(
                    samples, truth, PHASES.index("rebook"), method, quantity=q
                )
                c.update(first=grouped["first"], targets=grouped["targets"])
        for label, c in queue.items():
            c.update(replay(samples, truth, *REPLAYS[label]))
        # G was available at registration, outside the waiting cohort.
        for mask in product((False, True), repeat=len(PENDING_EVENTS)):
            lost = {
                name: pair
                for (name, pair), drop in zip(PENDING_EVENTS.items(), mask, strict=True)
                if drop
            }
            if lost:
                omissions.setdefault("+".join(lost), Counter()).update(
                    replay(samples, truth, "estimate", True, True, lost=lost.values())
                )
    return {
        "accepted": accepted,
        "current": decisions,
        "firstCheck": timing,
        "rebookByQuantity": by_quantity,
        "postHocQueue": queue,
        "postHocMissingEvents": omissions,
        "cost": costs,
    }


if __name__ == "__main__":
    print(json.dumps(audit(read()), indent=2))
