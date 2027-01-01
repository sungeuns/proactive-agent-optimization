"""One opted-in item, one shipping threshold and at most one coupon, offline."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
WOO = ROOT / "optional" / "woo"
PHP = Path(__file__).with_suffix(".php")
PLAN = ROOT / "research/allowance-edge-plan.ko.md"
OUT = ROOT / "results/measured/allowance-edge.json"
UNITS = tuple(u + i for u in (85000, 100000, 110000, 115000) for i in (-1, 0, 1))
PROBES = (99999, 100000, 110000)
CODES = {
    0: "",
    1: "one",
    9999: "ae9999",
    10000: "save10",
    10001: "ae10001",
    15000: "ae15000",
    15001: "ae15001",
    200000: "ae200000",
}
EXTRA = {
    "free": "aefreight",
    "unknown": "notissued",
    "expired": "ended",
    "restricted": "private",
}
CAP = 100000
PIN = "41f63d48567146ccfd87535d0660ecc0a9b52f0a023506e7d485931503da8f40"


def sources():
    return {
        p.name: sha256(p.read_bytes()).hexdigest()
        for p in (
            PLAN,
            PHP,
            WOO / "bootstrap.php",
            WOO / "fixture.php",
            WOO / "terms_signal.php",
            WOO / "rest.php",
        )
    }


@contextmanager
def shop():
    from .woo import runtime

    # Extend the copied fixture's *synthetic* coupon lists only. Keep all checks
    # on nonce, response status, location, selected shipping and one-item totals.
    checkout = (WOO / "rest.php").read_text()
    marker = "'', 'one', 'save10'"
    require(checkout.count(marker) == 2)
    names = [s for s in [*CODES.values(), EXTRA["free"]] if s.startswith("ae")]
    checkout = checkout.replace(marker, marker + "," + ",".join(repr(n) for n in names))
    boot = (WOO / "bootstrap.php").read_text()
    hook = "if ($role==='rest')"
    require(boot.count(hook) == 1)
    with TemporaryDirectory(prefix="ae-cli-") as tmp:
        lab = Path(tmp)
        (lab / "rest.php").write_text(checkout)
        boot = boot.replace("__DIR__.'/rest.php'", json.dumps(str(lab / "rest.php")))
        boot = boot.replace("__DIR__", json.dumps(str(WOO))).replace(
            hook,
            "if ($role==='allowance_edge') { require "
            + json.dumps(str(PHP))
            + ";exit(1); }\n"
            + hook,
        )
        (lab / "bootstrap.php").write_text(boot)
        with patch.object(runtime, "HERE", lab), runtime.store(bytecode=True) as ask:
            yield ask


def measure():
    from .woo.runtime import PACKAGES

    data = {"sources": sources(), "groups": [], "controls": {}, "packages": PACKAGES}
    with shop() as ask, ThreadPoolExecutor(max_workers=3) as pool:
        data["versions"] = ask("versions")
        ids = ask("seed", items=[{"price": u, "sku": f"AE-{u}"} for u in UNITS])["ids"]
        require(ask("allowance_edge", op="coupons") == {"created": 6})

        def guest(pair):
            unit, code = pair
            sku = f"AE-{unit}"
            r = ask("rest", id=ids[sku], coupon=code)
            if r["status"] != "ready":
                require(r["count"] == 0 and r["total"] is None)
                return r["status"]
            require(
                (
                    r["sku"],
                    r["currency"],
                    r["decimals"],
                    r["count"],
                    r["tax"],
                    r["coupon_applied"],
                )
                == (sku, "KRW", 0, 1, 0, bool(code))
            )
            return [r["discount"], r["shipping"], r["total"]]

        def carts(prices, codes):
            return list(pool.map(guest, [(p, c) for p in prices for c in codes]))

        def configure(fee, before):
            require(
                ask("terms", cost=fee, threshold=CAP, before_coupon=before)
                == {"fee": fee, "minimum": CAP, "before_coupon": before}
            )

        for fee in (1, 15000):
            for before in (True, False):
                configure(fee, before)
                public = ask("allowance_edge", op="public")
                rows = carts(UNITS, CODES.values())
                print("Measured carts", fee, before, len(rows), flush=True)
                data["groups"].append(
                    {"before": before, "fee": fee, "public": public, "rows": rows}
                )

        controls = data["controls"]
        controls["minimum"] = carts(PROBES, EXTRA.values())
        require(ask("allowance_edge", op="either") == {"rule": "either"})
        controls["either"] = carts(PROBES, ["", "one", EXTRA["free"]])
        configure(15000, False)
        require(ask("allowance_edge", op="class") == {"extra": 7000})
        controls["class"] = carts(PROBES, ["", "one"])
        data["orders"] = ask("orders")["count"]
    return data


def prepare(signal, amount):
    """Validate the narrow non-taxable, whole KRW research profile."""
    require(set(signal) == {"unit", "delivery", "flat", "through"})
    require(all(type(n) is int for n in (*signal.values(), amount)))
    u, f, t = signal["unit"], signal["flat"], signal["through"]
    require(0 < u and 0 < f and -1 <= t <= u and amount >= 0)
    require(signal["delivery"] == (f if t == -1 else 0))
    return u, f, t, min(amount, u)


def total(signal, amount):
    """Predict a valid, fixed-cart, single-item coupon. Does not check eligibility."""
    u, f, t, d = prepare(signal, amount)
    return u - d + (f if d > t else 0)


def floor(signal, limit):
    """A necessary spend for *any* effective discount in [0,limit]."""
    u, f, t, d = prepare(signal, limit)
    # Evaluate the right endpoint in each nonempty shipping interval.
    if t < 0:
        return u - d + f
    if d <= t:
        return u - d
    return min(u - t, u - d + f)


def decide(plain, discounted, required):
    """An invalid coupon cannot serve a requirement or erase a valid no-code offer."""
    if discounted is None:
        return None if required else plain
    return discounted if required else min(plain, discounted)


LAYOUT = {
    "row": ["actual_discount", "selected_shipping", "total"],
    "units": list(UNITS),
    "discounts": list(CODES),
    "order": "Unit first, then discount or control in listed order. A string is a declined cart.",
    "cap": CAP,
    "freeMinimum": 100000,
    "controls": {
        "units": list(PROBES),
        "minimum": list(EXTRA),
        "either": ["none", "one", "free"],
        "class": ["none", "one"],
        "free": "1 KRW fixed-cart discount and free-shipping flag",
        "before": False,
        "fee": 15000,
        "classExtra": 7000,
    },
}


def score(groups, required, cap=CAP):
    """Pair every measured single coupon with the same item's no-code cart.

    For a ceiling (unknown realized discount), include the measured smaller
    coupons too. This is a separate comparison from a known single coupon.
    """
    counts = {
        "pairs": 0,
        "knownPass": 0,
        "exactError": 0,
        "holdDeliveryWrongDecision": 0,
        "couponCostsMore": 0,
        "passAtOrBelowLimit": 0,
        "floorExcludes": 0,
        "floorMissed": 0,
        "floorExtraChecks": 0,
        "maxOnlyMissed": 0,
        "maxOnlyOverstatesMinimum": 0,
        "holdDeliveryExtraChecks": 0,
        "holdDeliveryExcludes": 0,
    }
    for g in groups:
        for i, signal in enumerate(g["public"]):
            rows = g["rows"][i * len(CODES) : (i + 1) * len(CODES)]
            plain = rows[0][2]
            seen = []
            for d, r in zip(list(CODES)[1:], rows[1:], strict=True):
                seen.append(r[2])
                actual = decide(plain, r[2], required)
                known = decide(total(signal, 0), total(signal, d), required)
                frozen = plain - min(d, signal["unit"])
                bound = floor(signal, d)
                cheapest = decide(plain, min(seen), required)
                counts["pairs"] += 1
                counts["knownPass"] += actual <= cap
                counts["exactError"] += known != actual
                counts["holdDeliveryWrongDecision"] += (frozen <= cap) != (
                    actual <= cap
                )
                counts["couponCostsMore"] += r[2] > plain
                counts["passAtOrBelowLimit"] += cheapest <= cap
                counts["floorExcludes"] += bound > cap
                counts["floorMissed"] += cheapest <= cap < bound
                counts["floorExtraChecks"] += bound <= cap < cheapest
                counts["maxOnlyMissed"] += cheapest <= cap < known
                counts["maxOnlyOverstatesMinimum"] += known > cheapest
                counts["holdDeliveryExtraChecks"] += frozen <= cap < cheapest
                counts["holdDeliveryExcludes"] += frozen > cap
                require(frozen <= bound <= cheapest)
    return counts


def validate(data):
    require(data["orders"] == 0 and data["sources"] == sources())
    require(data["versions"]["woocommerce"] == "11.4.1")
    require(data["layout"] == LAYOUT)
    groups = data["groups"]
    require(
        [(g["fee"], g["before"]) for g in groups]
        == [(f, b) for f in (1, 15000) for b in (True, False)]
    )
    for g in groups:
        require(len(g["rows"]) == len(CODES) * len(UNITS))
        for i, (u, s) in enumerate(zip(UNITS, g["public"], strict=True)):
            require(
                s
                == {
                    "unit": u,
                    "delivery": g["fee"] if u < 100000 else 0,
                    "flat": g["fee"],
                    "through": -1 if u < 100000 else u if g["before"] else u - 100000,
                }
            )
            for j, d in enumerate(CODES):
                discount = min(d, u)
                expected = total(s, d)
                require(
                    g["rows"][i * len(CODES) + j]
                    == [discount, expected - u + discount, expected]
                )
    controls = data["controls"]
    require(set(controls) == {"minimum", "either", "class"})
    for k, n in [("minimum", 12), ("either", 9), ("class", 6)]:
        require(len(controls[k]) == n)
    # Compare matched prices and coupons to the ordinary post-discount group.
    last = groups[-1]
    rejected = 0
    rejected_choices = {"optionalPass": 0, "requiredPass": 0}
    unsafe = []
    class_errors = 0
    for i, u in enumerate(PROBES):
        start = UNITS.index(u) * len(CODES)
        zero, one = last["rows"][start : start + 2]
        minimum = controls["minimum"][4 * i : 4 * i + 4]
        require(minimum == [one] + ["coupon_rejected"] * 3)
        rejected += minimum.count("coupon_rejected")
        for _ in minimum[1:]:
            for rule, required in (("optionalPass", False), ("requiredPass", True)):
                cost = decide(zero[2], None, required)
                rejected_choices[rule] += cost is not None and cost <= CAP
        signal = last["public"][UNITS.index(u)]
        alternate = controls["either"][3 * i + 2][2]
        estimate = floor(signal, 1)
        if estimate > alternate:
            unsafe.append([u, estimate, alternate])
        require(controls["either"][3 * i : 3 * i + 3] == [zero, one, [1, 0, u - 1]])
        for j, row in enumerate([zero, one]):
            extra = 7000 if row[1] else 0
            class_errors += controls["class"][2 * i + j][2] != row[2]
            require(controls["class"][2 * i + j] == [j, row[1] + extra, row[2] + extra])
    return {
        "baseCarts": sum(len(g["rows"]) for g in groups),
        "controls": sum(map(len, controls.values())),
        "rejected": rejected,
        "rejectedChoices": rejected_choices,
        "eitherUnsafe": unsafe,
        "classMismatches": class_errors,
        "exploratoryCaps": {
            str(cap): score(groups, False, cap) for cap in (99000, 99999, 100001)
        },
        "required": score(groups, True),
        "optional": score(groups, False),
    }


def annotate(data):
    data["layout"] = LAYOUT
    data["summary"] = validate(data)
    return data


def check(data):
    require(validate(data) == data["summary"])
    require(sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest() == PIN)


def load():
    raw = OUT.read_bytes()
    require(sha256(raw).hexdigest() == PIN)
    result = json.loads(raw, object_pairs_hook=unique)
    check(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Run a disposable Woo shop and compare with the saved matrix",
    )
    args = parser.parse_args()
    data = load()
    if args.measure:
        check(annotate(measure()))
    print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()
