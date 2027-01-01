"""Post hoc two-quote comparison using only the existing anonymous Olist profiles."""

import json
import sys
from collections import Counter
from fractions import Fraction
from itertools import pairwise

from . import catch_fare_history as history

FILE = history.ROOT / "results/measured/catch-fare-counter.json"
CREDIT = history.CREDIT | {
    "changes": "Reused anonymous Olist rank profiles for a post hoc two-quote comparison and eligibility shape checks."
}


def endpoints(order):
    """Read the first and last positions of the stable price order, without replacement."""
    return [order[0], order[-1]] if len(order) >= 2 else list(order)


def choices(row):
    """Use rankings only. The earlier profile reversed ties within each price band."""
    unit = history.offers(row, "unit")
    reverse = history.offers(row, "reverse_tie")
    yield "ends", endpoints(unit)
    yield "reverse_ends", endpoints(reverse)
    for method in history.METHODS:
        yield method, history.offers(row, method)[:2]
    # Keep the first choice and hence the exact total quote count unchanged.
    for method in ("line", "regional_median", "rate_price", "reverse_tie"):
        order = history.offers(row, method)
        yield "second_" + method, unit[:1] + [i for i in order if i not in unit[:1]][:1]
    yield (
        "first_high_tie",
        unit[:1] + [i for i in reversed(reverse) if i not in unit[:1]][:1],
    )


def bands(row):
    """Relative order switches in the reverse-tie ranking exactly for equal prices."""
    order = history.offers(row, "unit")
    positions = {i: j for j, i in enumerate(history.offers(row, "reverse_tie"))}
    groups = []
    for i in order:
        if not groups or positions[groups[-1][-1]] < positions[i]:
            groups.append([])
        groups[-1].append(i)
    return groups


def random_ties(row):
    """Exact expectations over independent uniform permutations within price bands."""
    flags = row[2]
    groups = bands(row)
    if not groups:
        return {"unit": 0, "ends": 0, "quotes": 0}

    def miss(group):
        return sum(1 - (flags >> i & 1) for i in group)

    first = groups[0]
    fail = Fraction(miss(first), len(first))
    if len(first) == len(groups) == 1:
        return {"unit": 1 - fail, "ends": 1 - fail, "quotes": 1}

    def hit(index):
        if index == 0:
            return 1 - fail * Fraction(miss(first) - 1, len(first) - 1)
        second = groups[index]
        return 1 - fail * Fraction(miss(second), len(second))

    return {
        "unit": hit(int(len(first) == 1)),
        "ends": hit(len(groups) - 1),
        "quotes": 1 + fail,
    }


def check_shape(row):
    """Look only for contradictions. Passing this check cannot certify the tariff."""
    order = history.offers(row, "unit")
    flags = row[2]
    conflict = any(
        (flags >> a & 1) != (flags >> b & 1)
        for group in bands(row)
        for a, b in pairwise(group)
    )
    # A fixed fee and one free-shipping threshold can only yield 1*0*1*.
    bits = "".join(str(flags >> i & 1) for i in order)
    middle = "1" in bits.strip("1")
    return conflict, middle


def check(flags, indices):
    for q, i in enumerate(indices, 1):
        if flags & (1 << i):
            return True, q
    return False, len(indices)


def compare(rows):
    stats = Counter()
    uniform = Counter()
    methods = {}
    for row in rows:
        flags, count = row[2], row[-1]
        unit = history.offers(row, "unit")
        hit, cost = check(flags, unit[:2])
        tie, middle = check_shape(row)
        uniform.update({key: value * count for key, value in random_ties(row).items()})
        decision = len(unit) >= 3 and not flags & (1 << unit[0])
        stats.update(
            groups=count,
            eligible_groups=count * bool(flags),
            three_plus=count * (len(unit) >= 3),
            decision=count * decision,
            possible=count * bool(decision and flags),
            tie_conflict=count * tie,
            interior=count * middle,
            incompatible=count * (tie or middle),
        )
        for name, order in choices(row):
            success, quotes = check(flags, order)
            if name == "ends":
                history.need(quotes == cost)
                history.need(not flags or success or middle)
            methods.setdefault(name, Counter()).update(
                hits=count * success,
                quotes=count * quotes,
                gained=count * (success and not hit),
                lost=count * (hit and not success),
                failed=count * bool(flags and not success),
            )
    for name in ("unit", "reverse_tie", "oracle"):
        control = history.score(rows, name, 2)
        history.need(methods[name]["hits"] == control["first"])
        history.need(methods[name]["quotes"] == control["quotes"])
    return {
        "context": dict(stats),
        "methods": {k: dict(v) for k, v in methods.items()},
        "uniform_ties": {k: str(v) for k, v in uniform.items()},
    }


def run():
    saved = json.loads(history.FILE.read_bytes())
    history.verify(saved)
    results = {}
    for cap in history.CAPS:
        rows = history.select(saved, cap)
        results[cap] = {
            "all": compare(rows),
            "same": compare([r for r in rows if r[0] == "same"]),
            "mixed": compare([r for r in rows if r[0] == "mixed"]),
        }
    return {
        "credit": CREDIT,
        "analysis": "post hoc, stop at the first eligible item, at most two quotes",
        "history_evidence_sha256": history.PIN,
        "results": results,
    }


def verify(doc):
    history.need(history.encode(doc) == history.encode(run()))


if __name__ == "__main__":
    history.need(sys.argv[1:] in ([], ["--write"]))
    if sys.argv[1:]:
        data = history.encode(run()) + b"\n"
        with FILE.open("xb") as out:
            out.write(data)
    verify(json.loads(FILE.read_bytes()))
    print("Verified the post hoc two-quote Olist comparison.")
