"""Recheck eligibility screening under synthetic customer settings."""

import json
from itertools import product
from pathlib import Path

AMOUNTS = (
    76000,
    80000,
    85000,
    90000,
    90909,
    94000,
    95000,
    96000,
    99999,
    100000,
    100001,
    100909,
    100910,
    105000,
    109999,
    110000,
    110001,
    120000,
)
MODES = tuple(product(("excl", "incl"), ("excl", "incl"), (True, False)))
POLICIES = ("plain", "fixed", "restricted")
OUT = Path(__file__).resolve().parents[1] / "results/perk-sharing.json"


def check(ok):
    if not ok:
        raise ValueError("Unexpected synthetic cart or public price")


def same(actual, expected):
    # Distinguish 0, false and 0.0 in the observed Store API projection.
    check(json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True))


def gross(amount, zone):
    return amount + ((amount + 5) // 10 if zone == "A" else 0)


def terms(net, zone, discount, cart, before):
    basis = net if before else net - discount
    threshold_value = gross(basis, zone) if cart == "incl" else basis
    shipping = 0 if threshold_value >= 100000 else 15000
    taxable = net - discount
    due = gross(taxable, zone)
    return {
        "shipping": shipping,
        "discount": discount,
        "tax": due - taxable,
        "total": due + shipping,
    }


def expected(net, zone, policy, shop, cart, before):
    displayed = {
        "default": gross(net, "A") if shop == "incl" else net,
        "located": gross(net, zone) if shop == "incl" else net,
    }
    if policy == "restricted":
        quote = dict.fromkeys(
            ("sku", "currency", "decimals", "shipping", "discount", "tax", "total")
        )
        quote.update(status="coupon_rejected", count=0, coupon_applied=False)
    else:
        quote = dict(
            status="ready",
            sku="ZONE-PERK",
            currency="KRW",
            decimals=0,
            count=1,
            coupon_applied=policy == "fixed",
            **terms(net, zone, 10000 if policy == "fixed" else 0, cart, before),
        )
    return {"display": displayed, "quote": quote}


def observations(raw):
    check(set(raw) == {"orders", "versions", "panels"})
    same(raw["orders"], 0)
    same(
        raw["versions"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "UTC",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    check(len(raw["panels"]) == len(MODES))
    for panel, (shop, cart, before) in zip(raw["panels"], MODES):
        rules = {"minimum": 100000, "fee": 15000, "before_coupon": before}
        check(set(panel) == {"settings", "observations"})
        same(panel["settings"], {"shop": shop, "cart": cart, "A": rules, "B": rules})
        check(len(panel["observations"]) == len(AMOUNTS))
        for row, net in zip(panel["observations"], AMOUNTS):
            carts = {
                z: {k: expected(net, z, k, shop, cart, before) for k in POLICIES}
                for z in ("A", "B")
            }
            want = {"net": net, "carts": carts}
            if net == 100000:
                want["unprobed"] = {
                    z: {k: v["quote"] for k, v in g.items()} for z, g in carts.items()
                }
            if json.dumps(row, sort_keys=True) != json.dumps(want, sort_keys=True):
                raise ValueError(f"Check observed cart at {shop}/{cart}/{before}/{net}")
            yield shop, cart, before, row["carts"]


def estimates(display, zone, policy, shop, cart, before):
    # Only display prices and specified seller terms. No private totals or seed prices.
    d = 0 if policy == "plain" else 10000
    base, local = display["default"], display["located"]
    inclusive = shop == "incl"
    # Conservative when display has at most 10% added. The exact inverse below
    # additionally assumes the known default zone and the fixture rounding rule.
    floor = base * 10 // 11 if inclusive else base
    net = (base * 10 + 5) // 11 if inclusive else base
    # If the cart's threshold basis is unknown, retain all four possibilities.
    alternatives = {
        (mode, rule): terms(net, zone, d, mode, rule)["total"]
        for mode, rule in product(("incl", "excl"), (True, False))
    }
    return {
        "all": 0,
        "shelf": base,
        "face": base - d,
        "located_face": local - d,
        "bounded": floor - d,
        "located_bound": local - (gross(d, zone) if inclusive else d),
        "declared": alternatives[cart, before],
        "unknown_basis": min(alternatives.values()),
        "stale_basis": alternatives[cart, not before],
    }


def ready(quote, cap):
    return quote["status"] == "ready" and quote["total"] <= cap


def compare(rows, cap):
    counts, copies = {}, {}
    for shop, cart, before, carts in rows:
        for zone, policy in product(("A", "B"), POLICIES):
            guest = carts[zone][policy]
            quote = guest["quote"]
            target = ready(quote, cap)
            for name, value in estimates(
                guest["display"], zone, policy, shop, cart, before
            ).items():
                selected = value <= cap
                item = counts.setdefault(
                    name,
                    {"checks": 0, "found": 0, "missed": 0, "excess": 0, "requests": 0},
                )
                item["checks"] += selected
                item["found"] += selected and target
                item["missed"] += not selected and target
                item["excess"] += selected and not target
                # Projected calls when every guest gets their own initial product GET.
                # Localizing first requires cart, update-customer and another product GET.
                local = name.startswith("located_")
                item["requests"] += 4 if local else 1
                if selected:
                    item["requests"] += (1 if local else 3) + (policy != "plain")
            if policy == "restricted":
                source, label = carts[zone]["fixed"]["quote"], "fixed_to_restricted"
            else:
                source = carts["A" if zone == "B" else "B"][policy]["quote"]
                label = "A_to_B" if zone == "B" else "B_to_A"
            item = copies.setdefault(
                label, {"pairs": 0, "different": 0, "false_alert": 0, "missed": 0}
            )
            item["pairs"] += 1
            item["different"] += source != quote
            item["false_alert"] += ready(source, cap) and not target
            item["missed"] += not ready(source, cap) and target
    return {"screen": counts, "copy_quote": copies}


def report(raw):
    rows = list(observations(raw))
    primary = compare(rows, 100000)
    return {
        "carts": len(rows) * 6,
        "controls": len(MODES) * 6,
        "eligible_by_policy": {
            k: sum(
                ready(guests[k]["quote"], 100000)
                for *_, carts in rows
                for guests in carts.values()
            )
            for k in POLICIES
        },
        "changed_display": sum(
            v["display"]["default"] != v["display"]["located"]
            for *_, carts in rows
            for g in carts.values()
            for v in g.values()
        ),
        **primary,
        "shop": {
            kind: compare([r for r in rows if r[0] == kind], 100000)["screen"]
            for kind in ("incl", "excl")
        },
        "sensitivity": {
            str(cap): compare(rows, cap)["screen"] for cap in (90000, 110000)
        },
    }


if __name__ == "__main__":
    print(json.dumps(report(json.loads(OUT.read_bytes())), indent=2))
