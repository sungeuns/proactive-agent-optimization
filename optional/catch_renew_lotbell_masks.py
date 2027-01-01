"""Finite product-rule model. No WooCommerce instance, live data or paid plugin."""

import gzip
import json
from collections import Counter
from functools import cache
from hashlib import sha256
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_lotbell as lot
from tools import offerwatch_renew_twinbell_choices as legacy

SKUS = ["OW-Q", "OW-S"]
# Different option prices expose an accidental Q/S swap even at the same quantity sum.
UNITS = [96000, 97000]
SHIPPING = 4000
MAX_BUDGET = 150000000
CODES = ("11", "12", "21", "22")
BASKETS = dict(zip(CODES, product((1, 2), repeat=2), strict=True))
ALL = frozenset("".join(bits) for bits in product("01", repeat=4))
RECORDINGS = {
    "grid": "be35cdaf3d8709ddab6100bf21bffbf8175a846b90274b8de699731764e0ad87",
    "mirror": "13f44be389d036b1c3437051a1d245cadcdded2025e163871f678e2f2c09b14b",
}


def check(ok):
    if not ok:
        raise AssertionError("Inconsistent lot enumeration")


def profiles():
    for combine in ("yes", "no"):
        for lo in range(1, 5):
            for hi in range(lo, 5):
                for step in range(1, lo + 1):
                    if lo % step == hi % step == 0:
                        yield combine, lo, hi, step


def inventories():
    for q, s in product(range(5), repeat=2):
        yield "separate", q, s
    for n in range(5):
        yield "shared", n, n


def local(profile, inventory):
    mode, lo, hi, step = profile
    relation, q, s = inventory
    return {
        "product": {
            "id": 10,
            "type": "variable",
            "variations": [12, 11],
            "combine_variations": mode,
            "min_quantity": lo,
            "max_quantity": hi,
            "group_of_quantity": step,
        },
        "variations": [
            {"id": i, "parent_id": 10, "sku": sku} for i, sku in enumerate(SKUS, 11)
        ],
        "stock": {
            "relation": relation,
            "items": [
                {"sku": sku, "unit": unit, "left": left}
                for sku, unit, left in zip(SKUS, UNITS, (q, s), strict=True)
            ],
        },
    }


def physical(inventory):
    relation, q, s = inventory
    # Allocate Q first, then count S against its remaining pool.
    return {
        code
        for code, (a, b) in BASKETS.items()
        if a <= q and b <= (q - a if relation == "shared" else s)
    }


def reference(profile, inventory):
    mode, lo, hi, step = profile
    sizes = range(lo, hi + 1, step)
    if mode == "yes":
        permitted = {code for code, qty in BASKETS.items() if sum(qty) in sizes}
    else:
        permitted = {f"{a}{b}" for a, b in product(sizes, repeat=2)}
    return permitted & physical(inventory)


def mask(allowed):
    return "".join("1" if code in allowed else "0" for code in CODES)


def ordered(allowed):
    return [code for code in CODES if code in allowed]


def smaller(code):
    a, b = BASKETS[code]
    return {k for k, (x, y) in BASKETS.items() if x <= a and y <= b}


def bounds(valid):
    # Pointwise smallest downward-closed superset and largest safe subset.
    outer = {x for code in valid for x in smaller(code)}
    inner = {code for code in valid if smaller(code) <= valid}
    return inner, outer


@cache
def probes(masks):
    """Minimax exact decision tree for a fixed, unknown four-bit answer."""
    check(masks)
    if len(masks) == 1:
        return 0, next(iter(masks))
    candidates = []
    for i, code in enumerate(CODES):
        yes = frozenset(bits for bits in masks if bits[i] == "1")
        no = masks - yes
        if yes and no:
            ld, left = probes(no)
            rd, right = probes(yes)
            candidates.append((1 + max(ld, rd), (code, left, right)))
    return min(candidates, key=lambda x: x[0])


def expected(ok, total, budget):
    return {
        "total": total,
        "enough": ok,
        "verdict": "short" if not ok else "over" if total > budget else "possible",
    }


def errors(valid, stock):
    inner, outer = bounds(valid)
    check(inner <= valid <= outer <= stock)
    check(ordered(inner) in legacy.ALLOWED and ordered(outer) in legacy.ALLOWED)
    check((ordered(valid) in legacy.ALLOWED) == (outer == valid))

    return Counter(
        states=1,
        pairs=len(CODES),
        eligible=len(valid),
        legacyStockFalse=len(stock - valid),
        outsideLegacy=int(outer != valid),
        eligibleOutsideLegacy=len(valid) if outer != valid else 0,
        falseIfShrink=len(outer - valid),
        lostIfSafe=len(valid - inner),
    )


def audit_cell(profile, inventory):
    src = local(profile, inventory)
    valid = reference(profile, inventory)
    stock = physical(inventory)
    menu = lot.publish(src, SKUS)
    baseline = legacy.publish(src["stock"])
    check(
        menu
        == {
            "format": "OfferWatch-Lot-1",
            "skus": SKUS,
            "units": UNITS,
            "allowed": ordered(valid),
        }
    )
    check(baseline == {"skus": SKUS, "units": UNITS, "allowed": ordered(stock)})
    counts = errors(valid, stock)
    _, outer = bounds(valid)
    for code, (q, s) in BASKETS.items():
        total = SHIPPING + UNITS[0] * q + UNITS[1] * s
        for budget in (1, total - 1, total, total + 1, MAX_BUDGET):
            got = lot.choose(menu, SKUS, q, s, SHIPPING, budget)
            old = legacy.choose(baseline, SKUS, q, s, SHIPPING, budget)
            check(got == expected(code in valid, total, budget))
            check(old == expected(code in stock, total, budget))
            counts["testedBudgets"] += 1
            counts["falseLegacyPossible"] += (
                old["verdict"] == "possible" and got["verdict"] != "possible"
            )
            counts["missLegacyPossible"] += (
                old["verdict"] != "possible" and got["verdict"] == "possible"
            )
        # Both choose functions compare a single total to the budget. Count all
        # integer budgets analytically, separately from the five executions.
        width = MAX_BUDGET - total + 1
        counts["integerBudgetCases"] += MAX_BUDGET
        if code in valid:
            counts["integerBudgetPossible"] += width
        if code in stock - valid:
            counts["integerBudgetLegacyFalse"] += width
        if code in outer - valid:
            counts["integerBudgetShrinkFalse"] += width
    return mask(valid), counts


def formats():
    encodable = set()
    old = set()
    for bits in sorted(ALL):
        allowed = [code for code, bit in zip(CODES, bits, strict=True) if bit == "1"]
        base = {"skus": SKUS, "units": UNITS, "allowed": allowed}
        menu = base | {"format": "OfferWatch-Lot-1"}
        for code, (a, b) in BASKETS.items():
            answer = lot.choose(menu, SKUS, a, b, SHIPPING, MAX_BUDGET)
            check(answer["enough"] == (code in allowed))
        encodable.add(bits)
        try:
            legacy.choose(base, SKUS, 1, 1, SHIPPING, MAX_BUDGET)
        except ValueError:
            continue
        old.add(bits)
    return encodable, old


def recorded(mode):
    """Use final cart outcomes for the observed masks, never the merchant answer."""
    path = (
        Path(__file__).resolve().parents[1]
        / f"results/measured/catch-renew-lotbell-{mode}.json.gz"
    )
    raw = path.read_bytes()
    check(sha256(raw).hexdigest() == RECORDINGS[mode])
    doc = json.loads(gzip.decompress(raw))
    matched = {}
    counts, known, other = Counter(), Counter(), Counter()
    stock_families = {}
    settings = set()
    for row in doc["rows"]:
        req, state = row["request"], row["store"]
        key = (req["pool"], req["stock"], *req["hold"], req["rule"])
        check(key not in matched)
        valid = set()
        for code, cart in zip(CODES, state["carts"], strict=True):
            check(tuple(cart["qty"]) == BASKETS[code])
            ok = (
                cart["actual"] == cart["qty"]
                and not cart["errors"]
                and all(step["status"] == 201 for step in cart["steps"])
            )
            charge = sum(cart["qty"]) * req["unit"] + SHIPPING
            check(cart["valid"] is ok and cart["cart"] == (charge if ok else None))
            if ok:
                valid.add(code)
        bits = matched[key] = mask(valid)
        p = state["seller"]["product"]
        if req["rule"] == "other":
            check(p is None)
            other[bits] += 1
            continue
        profile = tuple(
            p[k]
            for k in (
                "combine_variations",
                "min_quantity",
                "max_quantity",
                "group_of_quantity",
            )
        )
        check(profile in profiles())
        settings.add(profile)
        shared = req["pool"] == "shared"
        inventory = ("shared" if shared else "separate", *state["free"])
        check(inventory in inventories())
        check(valid == reference(profile, inventory))
        stock_families.setdefault(inventory, set()).add(bits)
        counts.update(errors(valid, physical(inventory)))
        known[bits] += 1
    return matched, {
        "settings": len(settings),
        "stocks": len(stock_families),
        "counts": dict(counts),
        "countsByMask": dict(known),
        "largestKnownStockFamilySize": max(map(len, stock_families.values())),
        "unsupportedCartMasks": dict(other),
    }


def observations(reachable):
    grid, first = recorded("grid")
    mirror, second = recorded("mirror")
    check(grid == mirror and first == second)
    seen = set(first["countsByMask"])
    return {
        "installations": len(RECORDINGS),
        "pairedStatesIncludingUnsupported": len(grid),
        "masksObserved": len(seen),
        "onlyObserved": sorted(seen - reachable),
        "onlyModel": sorted(reachable - seen),
        "perInstallation": first,
    }


def run():
    encodable, old = formats()
    counts = Counter()
    frequencies = Counter()
    depths = Counter()
    largest = frozenset()
    for inventory in inventories():
        possible = set()
        for profile in profiles():
            bits, cell = audit_cell(profile, inventory)
            frequencies[bits] += 1
            possible.add(bits)
            counts.update(cell)
        possible = frozenset(possible)
        depth, _ = probes(possible)
        depths[str(depth)] += 1
        if len(possible) > len(largest):
            largest = possible
    reachable = frozenset(frequencies)
    check(old <= reachable <= encodable)
    return {
        "model": "synthetic-product-only",
        "pairsInOrder": list(CODES),
        "profiles": len(list(profiles())),
        "stocks": len(list(inventories())),
        "counts": dict(counts),
        "separateRecordedComparison": observations(reachable),
        "formats": {
            "legacy": sorted(old),
            "encodable": len(encodable),
            "reachable": len(reachable),
            "countsByMask": dict(frequencies),
            "unreachable": sorted(encodable - reachable),
        },
        "binaryFinalCartQueries": {
            "knownStockDepthHistogram": dict(depths),
            "largestKnownStockFamily": sorted(largest),
            "worstKnownStock": max(map(int, depths)),
            "unknownStock": probes(reachable)[0],
        },
    }


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True, indent=2))
