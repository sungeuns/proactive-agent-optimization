"""Offline sensitivity of cart shortlisting to discount ceilings and stale prices."""

import argparse
import json
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from tools.woo_watch import classify_price, load

from .woo.personal_reader import METHODS, profiles
from .woo.zone_coupon import COUPONS

REPORT = Path(__file__).resolve().parents[1] / "results/bounded-shortlist.json"
SOURCE = REPORT.with_name("woo-personal.json")
CASES = ("stable", "flip", "sparse")


@dataclass(frozen=True)
class Inputs:
    limit: int
    price: int
    coupon: int
    predicted_fee: int
    personal_cap: int
    common_cap: int
    stale: bool = False


@dataclass(frozen=True)
class Example:
    name: str
    inputs: Inputs
    actual_total: int
    withdrawal: str | None = None


def bounded(limit, price, maximum):
    """Missing evidence is never a zero discount or a reason to skip checkout."""
    if type(maximum) is not int or maximum < 0 or type(price) is not int or price <= 0:
        return "unknown"
    watch = {"limit_krw": limit, "max_discount_krw": maximum}
    return classify_price(watch, (price, True))


def choices(row):
    # The selector has no access to the observed checkout total or later withdrawal.
    price = None if row.stale else row.price
    predicted = row.price - row.coupon + row.predicted_fee
    return {
        "all": "confirm_cart",
        "forecast": "above" if predicted > row.limit else "confirm_cart",
        "personal_bound": bounded(row.limit, price, row.personal_cap),
        "common_bound": bounded(row.limit, price, row.common_cap),
        "unknown_bound": bounded(row.limit, price, None),
        # Broken controls. Each relaxes one of the lower bound's preconditions.
        "assume_zero": bounded(row.limit, price, 0),
        "coupon_only": bounded(row.limit, price, row.coupon),
        "trust_stale": bounded(row.limit, row.price, row.personal_cap),
    }


def tally(rows, *, details=False):
    methods = {}
    result = {
        "profiles": len(rows),
        "withdrawn_before": 0,
        "withdrawn_later": 0,
        "eligible": 0,
        "methods": methods,
    }
    for row in rows:
        if row.withdrawal == "before":
            result["withdrawn_before"] += 1
            continue
        decisions = choices(row.inputs)
        later = row.withdrawal == "later"
        eligible = not later and row.actual_total <= row.inputs.limit
        result["withdrawn_later"] += int(later)
        result["eligible"] += int(eligible)
        for name, reason in decisions.items():
            if name not in methods:
                methods[name] = {
                    "carts": 0,
                    "unknown": 0,
                    "revoked_after_cart": 0,
                    "missed": 0,
                }
                if details:
                    methods[name].update(selected=[], missed_ids=[])
            stats = methods[name]
            if reason == "above":
                if eligible:
                    stats["missed"] += 1
                    if details:
                        stats["missed_ids"].append(row.name)
            elif reason in ("confirm_cart", "unknown"):
                stats["carts"] += 1
                stats["unknown"] += int(reason == "unknown")
                stats["revoked_after_cart"] += int(later)
                if details:
                    stats["selected"].append(row.name)
            else:
                raise ValueError("Only in-stock synthetic offers are modeled")
    return result


def replay(data):
    # The six arms must agree on the public inputs and the six independent carts.
    # Collapse the repeats before making or scoring any hypothetical decision.
    groups = {case: {} for case in CASES}
    for t in data["trials"]:
        case, method = t["spec"]
        if method in groups[case]:
            raise ValueError("Duplicate trial")
        groups[case][method] = t
    output = {}
    combined = []
    for case, trials in groups.items():
        if trials.keys() != set(METHODS):
            raise ValueError("Missing or unexpected arm")
        people = profiles(case == "sparse")
        anchor = trials["shared"]
        terms = anchor["history"][1]["view"]["terms"]
        oracle = {k: r["cart"] for k, r in anchor["oracle"].items()}
        if not terms["stock"] or len(oracle) != 6:
            raise ValueError("Expected stock and six reference carts")
        for t in trials.values():
            if (
                t["history"][1]["view"]["terms"] != terms
                or t["history"][2]["view"]["terms"]
                != anchor["history"][2]["view"]["terms"]
                or t["history"][2]["view"]["terms"]["price"] != terms["price"]
                or not t["history"][2]["view"]["terms"]["stock"]
                or {k: r["cart"] for k, r in t["oracle"].items()} != oracle
                or {k for k, a in t["audit"].items() if a[0] == "revoked"}
                != {"P13", "P14"}
                or "P13" in t["applied"]
                or "P14" not in t["applied"]
                or t["applied"]["P14"]["revoked"] is None
            ):
                raise ValueError("Mismatched public quote, checkout or withdrawal")
        rows = []
        common_cap = max(value for _, value in COUPONS.values())
        for k, (country, code, limit) in people.items():
            coupon = COUPONS[code][1]
            zone = terms["zones"][country]
            price = terms["price"]
            basis = price if zone["before_coupon"] else price - coupon
            fee = 0 if basis >= zone["minimum"] else zone["fee"]
            inputs = Inputs(limit, price, coupon, fee, coupon, common_cap)
            total = oracle[country + "." + code]["total"]
            withdrawal = {"P13": "before", "P14": "later"}.get(k)
            rows.append(Example(k, inputs, total, withdrawal))
        output[case] = tally(rows, details=True)
        for method, label in (
            ("individual", "all"),
            ("shared", "all"),
            ("forecast", "forecast"),
            ("forecast_data", "forecast"),
        ):
            if (
                sorted(trials[method]["applied"])
                != output[case]["methods"][label]["selected"]
            ):
                raise ValueError("Observed cart choices disagree with replay")
        combined.extend(rows)
    return {"conditions": output, "pooled": tally(combined)}


# Disjoint from the replay. Bonus credit is applied after shipping. A verified
# ceiling includes the full possible bonus even where the order receives none.
PRICE = 132000
OBSERVED = {"fresh": PRICE, "stale_high": 143000, "stale_low": 126000}
FEE = 7300
COUPONS_KRW = (0, 700, 7600)
BONUS = 2800
LIMITS = (
    110000,
    121599,
    121600,
    124399,
    124400,
    128500,
    129200,
    131299,
    131300,
    131999,
    132000,
    138600,
    152000,
)


def grid(status, credit, changed):
    price = OBSERVED[status]
    rows = []
    for before, coupon, limit in product((False, True), COUPONS_KRW, LIMITS):
        predicted_basis = price if before else price - coupon
        predicted_fee = 0 if predicted_basis >= PRICE else FEE
        final_before = before != changed
        final_fee = FEE if coupon and not final_before else 0
        total = PRICE - coupon + final_fee - credit
        inputs = Inputs(
            limit,
            price,
            coupon,
            predicted_fee,
            coupon + BONUS,
            max(COUPONS_KRW) + BONUS,
            status != "fresh",
        )
        rows.append(Example(f"{int(before)}-{coupon}-{limit}", inputs, total))
    return rows


def stress():
    combined = []
    groups = []
    for status, credit, changed in product(OBSERVED, (0, BONUS), (False, True)):
        rows = grid(status, credit, changed)
        groups.append(
            {
                "price": status,
                "credit": credit,
                "shipping_changed": changed,
                **tally(rows),
            }
        )
        combined.extend(rows)
    return {
        "inputs": {
            "current_price": PRICE,
            "observed_prices": OBSERVED,
            "minimum": PRICE,
            "fee": FEE,
            "coupons": list(COUPONS_KRW),
            "bonus_cap": BONUS,
            "limits": list(LIMITS),
        },
        "conditions": groups,
        "pooled": tally(combined),
    }


def run():
    return {"source": SOURCE.name, "replay": replay(load(SOURCE)), "stress": stress()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    result = run()
    text = json.dumps(result, indent=2) + "\n"
    if parser.parse_args().check:
        if REPORT.read_text(encoding="utf-8") != text:
            raise SystemExit("Saved screening results differ from the replay")
    else:
        REPORT.write_text(text, encoding="utf-8")
    for section in ("replay", "stress"):
        print(section, result[section]["pooled"])
