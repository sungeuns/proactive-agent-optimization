"""Controlled transitions between recorded baskets. No network, new carts or timers."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import NamedTuple

from tools import offerwatch_renew_lotbell as lot

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured"
OUT = DATA / "catch-renew-lotsync-coverage.json"
PINS = {
    "grid": "be35cdaf3d8709ddab6100bf21bffbf8175a846b90274b8de699731764e0ad87",
    "mirror": "13f44be389d036b1c3437051a1d245cadcdded2025e163871f678e2f2c09b14b",
}
RULES = ("open", "cap3", "min3", "even", "triple", "four", "each2", "each1")
CODES = ("11", "12", "21", "22")
ALL = frozenset(CODES)
SKUS = ["OW-Q", "OW-S"]


class Key(NamedTuple):
    pool: str
    n: int
    q: int
    s: int
    rule: str


class Sample(NamedTuple):
    cart: frozenset
    merchant: frozenset | None


def check(ok):
    if not ok:
        raise AssertionError("LotSync grid mismatch")


def final_cart(cart, code, reverse):
    qty = list(map(int, code))
    check(cart["qty"] == qty and 1 <= len(cart["steps"]) <= 2)
    actual = [0, 0]
    for i, step in enumerate(cart["steps"]):
        side = 1 - i if reverse else i
        check(step["sku"] == SKUS[side])
        if step["status"] == 201:
            # A lot-size warning on the first item may clear on the second.
            actual[side] = qty[side]
        else:
            check(
                step["status"] == 400 and step["error"] and i + 1 == len(cart["steps"])
            )
    check(actual == cart["actual"])
    shipping = 4000 if any(actual) else 0
    total = 96000 * sum(actual) + shipping
    ok = actual == qty and not cart["errors"]
    check(cart["shipping"] == shipping and cart["total"] == total)
    check(cart["valid"] is ok and cart["cart"] == (total if ok else None))
    return ok


def load(mode):
    raw = (DATA / f"catch-renew-lotbell-{mode}.json.gz").read_bytes()
    check(sha256(raw).hexdigest() == PINS[mode])
    doc = json.loads(gzip.decompress(raw))
    reverse = mode == "mirror"
    check(doc["mode"] == mode and doc["setup"]["reverse"] is reverse)
    rows = {}
    for row in doc["rows"]:
        req, r = row["request"], row["store"]
        key = Key(req["pool"], req["stock"], *req["hold"], req["rule"])
        check(key not in rows and req["unit"] == 96000)
        check(req["orders"] == [list(map(int, c)) for c in CODES])
        valid = frozenset(
            code
            for code, cart in zip(CODES, r["carts"], strict=True)
            if final_cart(cart, code, reverse)
        )
        menu = lot.publish(r["seller"], SKUS)
        if key.rule == "other":
            check(menu["allowed"] is None and menu["units"] == [None, None])
            allowed = None
        else:
            check(menu["units"] == [96000, 96000])
            allowed = frozenset(menu["allowed"])
            check(allowed == valid)
        rows[key] = Sample(valid, allowed)
    keys = {
        Key(pool, n, q, s, rule)
        for pool in ("shared", "mixed", "separate")
        for n in range(1, 5)
        for q, s in product(range(n + 1), repeat=2)
        if pool != "shared" or q + s <= n
        for rule in (*RULES, "other")
    }
    check(rows.keys() == keys)
    return rows


def compare(old, new):
    """Return (accepted, probed) sets. All prices and other terms stay fixed."""
    before, truth = old.cart, new.cart
    known = old.merchant is not None and new.merchant is not None
    # If either projection is missing, require a new check for every target.
    dirty = old.merchant ^ new.merchant if known else ALL
    gains = new.merchant - old.merchant if known else ALL
    return {
        "reuse": (before, frozenset()),
        "previousOnly": (before & truth, before),
        "changed": ((before - dirty) | (truth & dirty), dirty),
        "recheckGains": ((before - dirty) | (truth & gains), gains),
        "every": (truth, ALL),
    }


def histories(a, b, c):
    """Counts for one A→B→C path. Compare endpoint differences to retained touches."""
    touches = (a ^ b) | (b ^ c)
    net = a ^ c
    brief = b - a - c
    interrupted = (a & c) - b
    check(touches - net == brief | interrupted)
    # If A→B was silently missed, rechecking only B→C's list keeps stale
    # answers wherever B and C agree. A complete interval list avoids this.
    last_only = b ^ c
    incremental = (a - last_only) | (last_only & c)
    check((a - touches) | (touches & c) == c)
    check((a - net) | (net & c) == c)
    return {
        "paths": 1,
        "orders": len(ALL),
        "newAtMiddle": len(b - a),
        "stillOpenAtEnd": len((b - a) & c),
        "onlyAtMiddle": len(brief),
        "interruptedThenBack": len(interrupted),
        "touched": len(touches),
        "endpointChanges": len(net),
        "lastOnlyFalseAllowed": len(incremental - c),
        "lastOnlyMissed": len(c - incremental),
        "lost21AtMiddle": int("21" in brief),
    }


def scenarios(rows):
    """Vary one input field at a time. Both directions get equal weight."""
    for key in sorted(rows):
        if key.rule not in RULES:
            continue
        for rule in RULES:
            if rule != key.rule:
                yield ("rule",), key, key._replace(rule=rule)
        yield ("unsupportedNext",), key, key._replace(rule="other")
        for field in ("n", "q", "s"):
            for value in range(5):
                target = key._replace(**{field: value})
                if target == key or target not in rows:
                    continue
                names = ["stock"] if field == "n" else ["hold", "hold" + field.upper()]
                # Only the shared fixture has just one stock owner. For mixed
                # and separate, the same n sets two owners simultaneously.
                shared = field == "n" and key.pool == "shared"
                if shared:
                    names.append("stockShared")
                if abs(value - getattr(key, field)) == 1:
                    names.append(names[0] + "OneUnit")
                    if shared:
                        names.append("stockSharedOneUnit")
                yield tuple(names), key, target


def transition(before, after):
    return Counter(
        states=1,
        changedStates=int(before != after),
        bothDirections=int(bool(before - after) and bool(after - before)),
        pairs=len(ALL),
        unchangedAllowed=len(before & after),
        unchangedDenied=len(ALL - before - after),
        gained=len(after - before),
        lost=len(before - after),
    )


def audit(rows):
    counts = defaultdict(Counter)
    ways = defaultdict(lambda: defaultdict(Counter))
    rounds = defaultdict(Counter)
    rules = defaultdict(Counter)
    watch = defaultdict(Counter)
    for groups, x, y in scenarios(rows):
        old, new = rows[x], rows[y]
        before, after = old.cart, new.cart
        transitions = transition(before, after)
        decisions = compare(old, new)
        for group in groups:
            counts[group].update(transitions)
            for method, (accepted, probes) in decisions.items():
                ways[group][method].update(
                    checks=len(probes),
                    falseAllowed=len(accepted - after),
                    missed=len(after - accepted),
                )
            if group != "unsupportedNext":
                rounds[group].update(histories(before, after, before))
        if groups == ("rule",):
            rules[x.rule + ">" + y.rule].update(transitions)
            for code in CODES:
                outcome = (
                    ("keep" if code in after else "lost")
                    if code in before
                    else ("gained" if code in after else "deny")
                )
                watch[code][outcome] += 1
    result = {}
    for name, total in counts.items():
        check(
            total["pairs"]
            == sum(
                total[k]
                for k in ("unchangedAllowed", "unchangedDenied", "gained", "lost")
            )
        )
        for method in ("changed", "recheckGains", "every"):
            check(
                ways[name][method]["falseAllowed"] == ways[name][method]["missed"] == 0
            )
        if name != "unsupportedNext":
            check(total["gained"] == total["lost"])
            check(ways[name]["changed"]["checks"] == total["gained"] + total["lost"])
            check(ways[name]["recheckGains"]["checks"] == total["gained"])
        result[name] = {"transitions": total, "methods": dict(ways[name])}
        if name in rounds:
            result[name]["returnToStart"] = rounds[name]
    # A third rule can hide a transient opening even if it differs from A.
    paths = Counter()
    for key in rows:
        if key.rule not in RULES:
            continue
        for middle in RULES:
            if middle == key.rule:
                continue
            for last in RULES:
                if last != middle:
                    paths.update(
                        histories(
                            rows[key].cart,
                            rows[key._replace(rule=middle)].cart,
                            rows[key._replace(rule=last)].cart,
                        )
                    )
    return {
        "groups": result,
        "byRuleTransition": {k: [v["lost"], v["gained"]] for k, v in rules.items()},
        "rulePerOrder": dict(watch),
        "twoRuleChangesIncludingReturns": paths,
    }


def run():
    first = load("grid")
    repeat = load("mirror")
    check(first == repeat)
    summary = audit(first)
    check(encode(summary) == encode(audit(repeat)))
    return {
        "study": "controlled-grid-pairing",
        "sourceSha256": PINS,
        "logicSha256": {
            p: sha256((ROOT / p).read_bytes()).hexdigest()
            for p in (
                "optional/catch_renew_lotsync_coverage.py",
                "tools/offerwatch_renew_lotbell.py",
                "tools/offerwatch_renew_twinbell.py",
            )
        },
        "pairedInstallations": 2,
        "perInstallation": True,
        "casesPerInstallation": len(first),
        "unitKRW": 96000,
        "shippingKRW": 4000,
        "ruleTransitionColumns": ["falseAllowedIfReuse", "missedIfReuse"],
        **summary,
    }


def encode(result):
    return json.dumps(result, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    args = sys.argv[1:]
    if args not in ([], ["--emit"]):
        raise SystemExit("Expected no arguments or --emit")
    payload = encode(run())
    if args:
        sys.stdout.write(payload)
    else:
        check(OUT.read_bytes() == payload.encode())
        print("LotSync controlled pairing verified for both installations.")
