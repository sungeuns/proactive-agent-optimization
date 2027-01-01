"""Reconstruct all synthetic Store API totals independently of the seller checker."""

import json


def equal(actual, expected):
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Unexpected synthetic seller evidence")


def facts(name, country):
    why = {
        "additional": "campaigns",
        "automatic": "extension",
        "personal_shipping": "extension",
        "unsigned": "unconfirmed",
    }.get(name)
    if name == "local" and country == "KR":
        why = "zone"
    if why:
        return {"incomplete": why}
    mode = name if name in ("either", "both") else "min_amount"
    if name == "split":
        mode = "either" if country == "KR" else "both"
    return {
        "price": 110000,
        "discount": 15000,
        "grants": mode != "min_amount",
        "flat": paid(name, country),
        "mode": mode,
        "minimum": 100000 if name == "threshold" else 130000,
    }


def paid(name, country):
    if name in ("single", "threshold"):
        if country == "JP":
            return [9000]
        return [25000] if name == "threshold" else [15000]
    return [3000, 15000] if country == "KR" else [5000, 9000]


def cart(name, country, local, buyer, action):
    discount = {"none": 0, "public": 15000, "extra": 33000, "pair": 48000}[action]
    price = 85000 if buyer and name == "automatic" else 110000
    subtotal = price - discount
    charges = paid(name, country)
    if local:
        charges = [500]
    elif buyer and name == "personal_shipping":
        charges = [0, 0]
    auto = charges[-1]
    if (name == "threshold" and action == "none") or (
        action == "public"
        and (name == "either" or (name == "split" and country == "KR"))
    ):
        charges = [0, *charges]
        auto = 0
    return {
        "action": action,
        "local": local,
        "buyer": buyer,
        "auto": [auto, subtotal + auto],
        "selected": [[fee, subtotal + fee] for fee in charges],
    }


def observed(carts):
    return min(total for c in carts for _, total in c["selected"])


def compare(rows, ceiling=None):
    # A floor equal to the ceiling must still trigger a personalized quote.
    report = {}
    for key in ("guest", "either_auto", "all_guest", "guard"):
        overs = misses = skip = 0
        for item in rows:
            amount = item[key]
            if amount is None:
                continue
            observed_min = item["best"]
            overs += int(amount > observed_min)
            if ceiling is not None:
                skip += int(amount > ceiling)
                misses += int(observed_min <= ceiling < amount)
        report[key] = {"high": overs, "skipped": skip, "missed": misses}
    if ceiling is not None:
        report["possible"] = sum(x["best"] <= ceiling for x in rows)
    return report


def audit(data):
    equal(sorted(data), ["cases", "orders", "versions"])
    equal(data["orders"], 0)
    equal(
        data["versions"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    steps = [
        "single",
        "threshold",
        "multiple",
        "either",
        "both",
        "split",
        "additional",
        "automatic",
        "personal_shipping",
        "unsigned",
        "local",
    ]
    items = []
    carts = selections = 0
    for entry, name in zip(data["cases"], steps, strict=True):
        equal(sorted(entry), ["name", "queries", "zones"])
        equal(entry["name"], name)
        equal(
            entry["queries"],
            35 if name == "local" else 12 if name in steps[6:10] else 34,
        )
        for zone, country in zip(entry["zones"], ("KR", "JP"), strict=True):
            equal(sorted(zone), ["carts", "country", "floor", "policy"])
            equal(zone["country"], country)
            expected = facts(name, country)
            equal(zone["policy"], expected)
            groups = [(False, False), (False, True)]
            if name == "local" and country == "KR":
                groups.extend([(True, False), (True, True)])
            reference = []
            for local, buyer in groups:
                for action in ("none", "public"):
                    reference.append(cart(name, country, local, buyer, action))
            if name == "additional":
                reference.extend(
                    cart(name, country, False, True, a) for a in ("extra", "pair")
                )
            equal(zone["carts"], reference)
            carts += len(reference)
            selections += sum(len(c["selected"]) for c in reference)
            best = observed(reference)
            equal(zone["floor"], None if "incomplete" in expected else best)
            items.append(
                {
                    "guest": reference[1]["auto"][1],
                    "either_auto": min(c["auto"][1] for c in reference[:2]),
                    "all_guest": observed(reference[:2]),
                    "best": best,
                    "guard": zone["floor"],
                }
            )
    return {
        "carts": carts,
        "selections": selections,
        "zones": len(items),
        "reported": sum(x["guard"] is not None for x in items),
        "thresholds": {
            str(limit): compare(items, limit)
            for limit in (70000, 90000, 97000, 100000, 110000)
        },
    }
