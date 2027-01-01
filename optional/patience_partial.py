"""Offline single-item shipping replay. No request, session or store is opened."""

import argparse
import json
from copy import deepcopy
from hashlib import sha256
from itertools import permutations

from tools.sale_times import require

from . import parcel_woo_rank as lab
from . import patience_store as store

OUT = store.ROOT / "results/patience-partial.json"
PIN = "5ed4f671393fabd61d65fe1c5591a29d4624f73c7573d69561107a32050a013f"
OLD_PIN = "29a73ac1ebdf054f75c1d110e0575ffbc963c4f118325a78d595786b3aca726b"
ORDERS = tuple(permutations(range(3)))


def partial(public, settings):
    """Use a single explicit class amount only. None means price-only eligibility."""
    uniform = lab.estimate(public, settings)
    if uniform is not None:
        return uniform
    try:
        copy = deepcopy(settings)
        (paid,) = (
            m["settings"]
            for m in copy["methods"]
            if m["enabled"] is True and m["method_id"] == "flat_rate"
        )
        require(paid["cost"]["value"] == "" and paid["type"]["value"] == "class")
        paid["cost"]["value"] = "0"
        blank = set()
        for p in copy["products"]:
            key = p["shipping_class_id"]
            field = f"class_cost_{key}" if key else "no_class_cost"
            if paid[field]["value"] == "":
                blank.add(field)
        # Zeros on blank rows are validation placeholders, never returned as rates.
        for field in blank:
            paid[field]["value"] = "0"
        values = lab.estimate(public, copy)
        require(values is not None)
        classes = {p["id"]: p["shipping_class_id"] for p in copy["products"]}
        return [
            amount
            if classes[uid] and f"class_cost_{classes[uid]}" not in blank
            else None
            for (uid, _, _), amount in zip(public, values, strict=True)
        ]
    except (KeyError, TypeError, ValueError):
        return None


def choose(public, fees, order, prefer):
    """One slot. Within a tier the registration order is authoritative."""
    fallback = None
    for i in order:
        amount = fees[i] if fees is not None else None
        if public[i][2] + (amount or 0) > lab.BUDGET:
            continue
        if amount is not None or not prefer:
            return i
        if fallback is None:
            fallback = i
    return fallback


def score(public, fees, carts, prefer=True):
    picks = [choose(public, fees, order, prefer) for order in ORDERS]
    good = []
    for (uid, _, unit), q in zip(public, carts, strict=True):
        require(q["item"] == uid and q["unit"] == unit and 0 < unit < 125000)
        if q["rates"]:
            require(
                q["calculated"] and q["total"] == unit + q["shipping"] == q["shown"]
            )
            require([n for _, n, on in q["rates"] if on] == [q["shipping"]])
        else:
            require(q["total"] is None and q["shipping"] is None)
        good.append(q["total"] is not None and q["total"] <= lab.BUDGET)
    return {
        "schedules": len(picks),
        "opportunities": len(picks) if any(good) else 0,
        "attempts": sum(i is not None for i in picks),
        "confirmed": sum(good[i] for i in picks if i is not None),
        "unavailable": sum(not carts[i]["rates"] for i in picks if i is not None),
        "picks": [i + 1 if i is not None else None for i in picks],
    }


def replay(public, settings, carts):
    existing = lab.estimate(public, settings)
    fees = partial(public, settings)
    return {
        "fees": fees,
        "refresh": score(public, existing, carts),
        "in_order": score(public, fees, carts, False),
        "known_first": score(public, fees, carts),
    }


def load(path, pin):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == pin)
    return json.loads(data)


def report():
    d = store.check(load(store.DATA, PIN))
    scenes = {}
    support = 0
    for name, row in d["cases"].items():
        public, carts = row["api"], row["receipts"]
        result = replay(public, row["final"]["settings"], carts)
        first = partial(public, row["initial"]["settings"])
        result["initial_known_first"] = score(public, first, carts)
        for amount, q in zip(result["fees"] or [None] * 3, carts, strict=True):
            if amount is not None:
                require(q["shipping"] == amount)
                support += 1
        scenes[name] = result
    primary = {
        policy: {
            metric: sum(r[policy][metric] for r in scenes.values())
            for metric in scenes["no_rate"][policy]
            if metric != "picks"
        }
        for policy in ("refresh", "in_order", "known_first", "initial_known_first")
    }
    old = load(lab.REPORT, OLD_PIN)["steps"]["blank_rate"]
    cross = replay(old["public"]["products"], old["local"]["settings"], old["carts"])
    require(cross["fees"] == [q["shipping"] for q in old["carts"]])
    return {
        "source": PIN,
        "capKRW": lab.BUDGET,
        "orders": [[i + 1 for i in order] for order in ORDERS],
        "measuredCarts": sum(len(r["receipts"]) for r in d["cases"].values()),
        "knownFees": support,
        "primary": primary,
        "cases": scenes,
        "separateBlankRate": {"source": OLD_PIN, **cross},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = report()
    if args.write:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    require(json.loads(OUT.read_bytes()) == result)
    print(json.dumps(result["primary"], indent=2))


if __name__ == "__main__":
    main()
