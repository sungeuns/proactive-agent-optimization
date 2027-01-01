"""Offline evidence for quantity returns. Uses frozen carts, no LotKeep implementation."""

import gzip
import json
import math
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product

from . import catch_renew_lotsync_coverage as grid

OUT = grid.DATA / "catch-renew-lotkeep-evidence.json"
SYNC = {
    "first": "704800138706959c3e43029b0297538c7c85cb20831bdd7c781f5bfe87e4d5f6",
    "repeat": "1f5c065f4a4c509ce54125f6e637821b5b035f65d7466d94b5a61f00d8b63e4e",
}
CODES = grid.CODES
INDEX = {code: 1 << i for i, code in enumerate(CODES)}
COSTS = {code: sum(map(int, code)) * 96000 + 4000 for code in CODES}
ALL = 15
UNKNOWN = (None, None)
check = grid.check


def mask(codes):
    return sum(INDEX[code] for code in codes)


def summarize(menus, base=100, prior=None):
    """Public menu identity includes prices. A repeated observation keeps its seq."""
    check(len(menus) > 0)
    latest = dict.fromkeys(CODES, 0) if prior is None else dict(prior)
    check(set(latest) == set(CODES) and all(0 <= x < base for x in latest.values()))
    prev = None
    seq = base - 1
    for item in menus:
        if item == prev:
            continue
        seq += 1
        prev = item
        _, available = item
        if available is not None:
            for code, bit in INDEX.items():
                if not available & bit:
                    latest[code] = seq
    return seq, latest


def affordable(menu, code, budget):
    price, available = menu
    return (
        available is not None
        and bool(available & INDEX[code])
        and sum(map(int, code)) * price + 4000 <= budget
    )


def detect(menus, code, budget, base=100, prior=None):
    seq, latest = summarize(menus, base, prior)
    ends = affordable(menus[0], code, budget) and affordable(menus[-1], code, budget)
    return {
        "advance": seq - base,
        "lastShort": latest[code],
        "possibleAtEnds": ends,
        "gap": ends and seq - base >= 2,
        "witness": ends and base < latest[code] < seq,
    }


def entropy(groups):
    """Posterior uncertainty and best deterministic error on this finite population."""
    total = mistakes = ambiguous = 0
    terms = []
    for no, yes in groups.values():
        n = no + yes
        total += n
        if no and yes:
            ambiguous += n
            mistakes += min(no, yes)
            terms.extend((no * math.log2(n / no), yes * math.log2(n / yes)))
    return {
        "buckets": len(groups),
        "ambiguousCases": ambiguous,
        "minimumErrors": mistakes,
        "conditionalBits": round(math.fsum(terms) / total, 8) if total else None,
    }


def grid_classes(rows):
    # Count coincident outcomes with multiplicity. Keep each rule name in its slot.
    patterns = Counter()
    for key in rows:
        if key.rule != "open":
            continue
        observations = []
        for rule in grid.RULES:
            row = rows[key._replace(rule=rule)]
            observations.append((mask(row.merchant), mask(row.cart)))
        patterns[tuple(observations)] += 1
    check(sum(patterns.values()) == 142)
    return patterns


def rates():
    return Counter(tp=0, fp=0, fn=0, tn=0)


def score(counts, truth, prediction, n):
    counts[("tp" if truth else "fp") if prediction else ("fn" if truth else "tn")] += n


def paired(patterns, width):
    counts = Counter()
    methods = {
        name: rates()
        for name in ("silent", "gap", "gapSameMenu", "anyBlocked", "lastShort")
    }
    features = {
        name: defaultdict(lambda: [0, 0])
        for name in (
            "noSignal",
            "advance",
            "codeAdvance",
            "codeMenusAdvance",
            "codeMenusAdvanceLastShort",
        )
    }
    by_code = {code: Counter() for code in CODES}
    for vector, sites in patterns.items():
        for trace in product(set(vector), repeat=width):
            # Several rules can produce identical menus in a constrained inventory.
            n = sites * math.prod(vector.count(x) for x in trace)
            menus = tuple((96000, m) for m, _ in trace)
            carts = [a for _, a in trace]
            seq, latest = summarize(menus)
            gap = seq - 100
            same = menus[0] == menus[-1]
            counts["paths"] += n
            counts["noMenuChange"] += n * (gap == 0)
            counts["pathsWithRepeatedMenu"] += n * (gap < width - 1)
            for code, bit in INDEX.items():
                start, end = bool(carts[0] & bit), bool(carts[-1] & bit)
                counts["watchCases"] += n
                if not (start and end):
                    label = (
                        "endedBlocked"
                        if start
                        else "newlyOpen"
                        if end
                        else "blockedAtEnds"
                    )
                    counts[label] += n
                    if start:
                        counts["falseWithoutFinalGuard"] += n * (latest[code] > 100)
                    continue
                # Ground truth uses recorded guest cart outcomes, independent of seq.
                returned = any(not c & bit for c in carts[1:-1])
                counts["twoDeniedSamples"] += n * (
                    sum(not c & bit for c in carts[1:-1]) == 2
                )
                counts["bothOpen"] += n
                counts["returned"] += n * returned
                counts["sameMenuAtEnds"] += n * same
                counts["returnedToSameMenu"] += n * (returned and same)
                counts["otherChangesOnly"] += n * ((not returned) and gap >= 2)
                by_code[code].update(
                    bothOpen=n,
                    returned=n * returned,
                    gapFalse=n * (not returned and gap >= 2),
                    sameMenuGapFalse=n * (not returned and gap >= 2 and same),
                )
                predictions = (
                    False,
                    gap >= 2,
                    gap >= 2 and same,
                    100 < max(latest.values()),
                    100 < latest[code] < seq,
                )
                for votes, predicted in zip(methods.values(), predictions, strict=True):
                    score(votes, returned, predicted, n)
                keys = (
                    None,
                    gap,
                    (code, gap),
                    (code, menus[0], menus[-1], gap),
                    (code, menus[0], menus[-1], gap, latest[code]),
                )
                for buckets, key in zip(features.values(), keys, strict=True):
                    buckets[key][int(returned)] += n
    check(counts["paths"] == 142 * 8**width)
    check(
        counts["watchCases"]
        == sum(
            counts[k]
            for k in ("bothOpen", "endedBlocked", "newlyOpen", "blockedAtEnds")
        )
    )
    check(methods["lastShort"]["fp"] == methods["lastShort"]["fn"] == 0)
    # With fixed prices, total and total+1 accept the same cases. Total-1
    # cannot accept either endpoint, even if a quantity becomes available.
    budgets = {}
    for delta in (-1, 0, 1):
        eligible = 0
        for code in CODES:
            if affordable((96000, ALL), code, COSTS[code] + delta):
                eligible += by_code[code]["returned"]
        budgets[str(delta)] = {
            "cases": counts["watchCases"],
            "quantityReturnsWithinBudget": eligible,
        }
    return {
        "counts": counts,
        "byCode": by_code,
        "methodsAtBothOpen": methods,
        "byBudgetOffsetKRW": budgets,
        "withinFixedBudgetKRW": {
            str(limit): sum(by_code[c]["returned"] for c in CODES if COSTS[c] <= limit)
            for limit in (195999, 196000, 291999, 292000, 387999, 388000)
        },
        "information": {k: entropy(v) for k, v in features.items()},
    }


def sync_scenes(mode):
    raw = (grid.DATA / f"catch-renew-lotsync-{mode}.json.gz").read_bytes()
    check(sha256(raw).hexdigest() == SYNC[mode])
    doc = json.loads(gzip.decompress(raw))
    check(doc["mode"] == mode and len(doc["rows"]) == 288)
    scenes = {}
    previous = None
    seq = 0
    for row in doc["rows"]:
        name = row["step"][0]
        r = row["store"]
        frame = r["sync"]["frame"]
        item = frame["menu"]
        seq += item != previous
        previous = item
        check(seq == frame["seq"] and item == grid.lot.publish(r["seller"], grid.SKUS))
        unit = row["request"]["unit"]
        check(item["units"] == [unit] * 2 and unit in (96000, 97000))
        menu = (unit, mask(item["allowed"]))
        cart = r["carts"][0]
        check(cart["qty"] == [2, 1])
        ok = (
            cart["actual"] == [2, 1]
            and not cart["errors"]
            and all(x["status"] == 201 for x in cart["steps"])
        )
        check(cart["cart"] == (unit * 3 + 4000 if ok else None))
        check(ok == bool(menu[1] & INDEX["21"]))
        scenes.setdefault(name, []).append((menu, cart["cart"], seq))
    check(len(scenes) == 48 and all(len(s) == 6 for s in scenes.values()))
    return scenes


def sync_windows(scenes, width, budget):
    counts = Counter(
        windows=0,
        bothOpen=0,
        quantityReturn=0,
        priceOnlyReturn=0,
        blockedAtEnd=0,
        advanceOnlyFalse=0,
        witnessFalse=0,
        witnessMiss=0,
    )
    for scene in scenes.values():
        for i in range(7 - width):
            menus, carts, seqs = zip(*scene[i : i + width], strict=True)
            prediction = detect(menus, "21", budget, seqs[0])
            check(prediction["advance"] == seqs[-1] - seqs[0])
            counts["windows"] += 1
            counts["blockedAtEnd"] += carts[-1] is None
            possible = all(x is not None and x <= budget for x in (carts[0], carts[-1]))
            check(prediction["possibleAtEnds"] == possible)
            if possible:
                counts["bothOpen"] += 1
                blocked = None in carts[1:-1]
                expensive = any(x is not None and x > budget for x in carts[1:-1])
                counts["quantityReturn"] += blocked
                counts["priceOnlyReturn"] += expensive and not blocked
                counts["advanceOnlyFalse"] += prediction["gap"] and not blocked
                counts["witnessFalse"] += prediction["witness"] and not blocked
                counts["witnessMiss"] += blocked and not prediction["witness"]
    return counts


def hidden_rule(rows):
    """An actual cart exists even when the public projection says 'unknown'."""
    counts = Counter()
    for key, base in rows.items():
        if key.rule not in grid.RULES:
            continue
        missing = rows[key._replace(rule="other")]
        check(missing.merchant is None)
        start = (96000, mask(base.merchant))
        for code in base.cart:
            record = detect((start, UNKNOWN, start), code, COSTS[code])
            counts.update(
                bothOpen=1,
                hiddenCartBlocked=int(code not in missing.cart),
                hiddenCartAllowed=int(code in missing.cart),
                gapTriggers=int(record["gap"]),
                witnessTriggers=int(record["witness"]),
            )
    return dict(counts)


def fixed_endpoints(rows):
    """How many different answer vectors share a single pair of endpoint menus?"""
    key = grid.Key("separate", 4, 0, 0, "open")
    initial = rows[key]
    check(initial.cart == grid.ALL)
    results = {}
    for width in (3, 4):
        restored = set()
        for middle in product(grid.RULES, repeat=width - 2):
            states = [initial, *[rows[key._replace(rule=k)] for k in middle], initial]
            menus = [(96000, mask(s.merchant)) for s in states]
            seq, _ = summarize(menus)
            if seq - 100 != width - 1:
                continue
            # One answer per subscription. The same public message must serve
            # all four without the merchant knowing which one is watched.
            restored.add(
                "".join(
                    "1" if any(c not in state.cart for state in states[1:-1]) else "0"
                    for c in CODES
                )
            )
        results[str(width)] = {
            "advance": width - 1,
            "returnVectors": sorted(restored),
            "minFixedLengthExtraBits": (len(restored) - 1).bit_length(),
        }
    return results


def synthetic():
    # Sufficient stock. Same starting/ending menu, same sequence advance.
    a = (96000, ALL)
    blocked = (96000, 9)
    different = (96000, 7)
    over = (97000, ALL)
    return {
        k: detect(menus, "21", 292000)
        for k, menus in {
            "restored": [a, blocked, a],
            "unrelated": [a, different, a],
            "unknown": [a, UNKNOWN, a],
            "knownBlockThenUnknown": [a, blocked, UNKNOWN, a],
            "priceOnly": [a, over, a],
            "unchanged": [a, a, a],
            "stillBlocked": [a, blocked, blocked],
            "tooExpensiveNow": [a, blocked, over],
        }.items()
    }


def run():
    first, repeat = grid.load("grid"), grid.load("mirror")
    check(first == repeat)
    patterns = grid_classes(first)
    sync_a, sync_b = map(sync_scenes, ("first", "repeat"))
    observed = {}
    for width in (3, 4):
        result = {}
        for cap in (291999, 292000, 294999, 295000, 295001):
            counts = sync_windows(sync_a, width, cap)
            check(counts == sync_windows(sync_b, width, cap))
            result[str(cap)] = dict(counts)
        observed[str(width)] = result
    return {
        "pins": grid.PINS | SYNC,
        "logic": {
            path: sha256((grid.ROOT / path).read_bytes()).hexdigest()
            for path in (
                "optional/catch_renew_lotkeep_evidence.py",
                "optional/catch_renew_lotsync_coverage.py",
                "tools/offerwatch_renew_lotbell.py",
                "tools/offerwatch_renew_twinbell.py",
            )
        },
        "perInstallation": True,
        "orderTotalsKRW": COSTS,
        "recombinedLotBell": {str(w): paired(patterns, w) for w in (3, 4)},
        "recombinedUnknownMiddle": hidden_rule(first),
        "recombinedSameEndpoints": fixed_endpoints(first),
        "recordedLotSync21": observed,
        "synthetic21": synthetic(),
    }


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--emit"]):
        raise SystemExit("Expected no arguments or --emit")
    raw = encode(run())
    if sys.argv[1:]:
        sys.stdout.buffer.write(raw)
    else:
        check(raw == OUT.read_bytes())
        print("LotKeep: verified two matched grids and two ordered LotSync recordings.")
