"""Offline audit of synthetic coupon signals and the guest quotes they would trigger."""

import json
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "results/perk-native.json"
ISOLATION = OUT.with_name("perk-native-isolation.json")
VERSIONS = {
    "wordpress": "7.2",
    "woocommerce": "11.4.1",
    "database": "11.8.6",
    "php": "8.5.4",
    "db_schema": "11.4.1",
    "timezone": "UTC",
}
GRANTS = {"allow", "reauthorize", "approve_again"}
CLOSE = {"restrict", "trash", "delete", "withdraw", "rotate", "per_person", "draft"}
SPECIAL = {
    "create": ("coupon.created", "new_coupon"),
    "replacement": ("coupon.created", "new_coupon"),
    "trash": ("coupon.deleted", "trash_coupon"),
    "delete": (None, "delete_coupon"),
    "restore": ("coupon.restored", None),
    "return": (None, "decrease_coupon_usage_count"),
    **{op: (None, "increase_coupon_usage_count") for op in ("spent", "part", "last")},
    **{op: (None, None) for op in GRANTS | {"absent", "expired", "withdraw"}},
}
# Expected payable amounts in thousands of won (None means Store API rejection).
PLAN = [
    ("absent", None, None),
    ("create", 106, 106),
    ("allow", 106, 106),
    ("cut", 100, 100),
    ("caption", 100, 100),
    ("minimum", None, None),
    ("boundary", 100, 100),
    ("maximum", None, None),
    ("both", 100, 100),
    ("exclude_sale", 100, None),
    ("allow_sale", 100, 100),
    ("regular_only", 100, None),
    ("sale_only", None, 100),
    ("all_items", 100, 100),
    ("percent", 99, 99),
    ("limit", 99, 99),
    ("spent", None, None),
    ("return", 99, 99),
    ("expand", 99, 99),
    ("part", 99, 99),
    ("last", None, None),
    ("unlimited", 99, 99),
    ("restrict", None, None),
    ("other", None, None),
    ("lift", 99, 99),
    ("reauthorize", 99, 99),
    ("clock", 99, 99),
    ("expired", None, None),
    ("renew", 99, 99),
    ("trash", None, None),
    ("restore", 99, 99),
    ("republish", 99, 99),
    ("approve_again", 99, 99),
    ("delete", None, None),
    ("replacement", 100, 100),
    ("approve_again", 100, 100),
    ("withdraw", 100, 100),
    ("closed_change", 98, 98),
]
EXTRA = [
    ("absent", None, None),
    ("create", 106, 106),
    ("cut", 100, 100),
    ("allow", 100, 100),
    ("other", 100, 100),
    ("rotate", None, None),
    ("revert", 100, 100),
    ("reauthorize", 100, 100),
    ("per_person", 100, 100),
    ("global", 100, 100),
    ("reauthorize", 100, 100),
    ("draft", None, None),
    ("republish", 100, 100),
    ("approve_again", 100, 100),
    ("other", 100, 100),
    ("withdraw", 100, 100),
]
PRODUCTS = [
    {
        "sku": sku,
        "html": html,
        "offer": "110000",
        "price": "110000",
        "sale": sku == "LIGHT",
        "stock": True,
        "contains_name": False,
        "mentions_coupon": False,
    }
    for sku, html in (
        ("DESK", "110,000&#8361;"),
        (
            "LIGHT",
            "140,000&#8361; Original price was: 140,000&#8361;.110,000&#8361;Current price is: 110,000&#8361;.",
        ),
    )
]


def quote(sku, amount):
    if amount is None:
        return {
            "status": "coupon_rejected",
            "count": 0,
            "coupon_applied": False,
            "currency": None,
            "decimals": None,
            "discount": None,
            "shipping": None,
            "sku": None,
            "tax": None,
            "total": None,
        }
    return {
        "status": "ready",
        "count": 1,
        "coupon_applied": True,
        "currency": "KRW",
        "decimals": 0,
        "discount": (110 - amount) * 1000,
        "shipping": 0,
        "sku": sku,
        "tax": 0,
        "total": amount * 1000,
    }


def expected(plan):
    rows = []
    permitted = live = False
    revision = 0
    for op, left, right in plan:
        topic, hook = SPECIAL.get(op, ("coupon.updated", "update_coupon"))
        edited = permitted and hook is not None and op != "other"
        permitted = op in GRANTS or (permitted and op not in CLOSE)
        exhausted = op in {"spent", "last"}
        current = permitted and not exhausted and op != "expired"
        event = None
        if live != current or (
            current and op not in {"caption", "limit", "part", "expand", "other"}
        ):
            revision += 1
            event = {
                "scope": "PAIR",
                "revision": revision,
                "action": "recheck" if current else "retire",
            }
        live = current
        rows.append(
            {
                "op": op,
                "topics": [topic] if topic else [],
                "hooks": [hook] if hook else [],
                "edited": edited,
                "permitted": permitted,
                "live": live,
                "exhausted": exhausted,
                "expired": op == "expired",
                "event": event,
                "products": PRODUCTS,
                "paths": [{"http": 404, "empty": False}, {"http": 200, "empty": True}],
                "quotes": [quote("DESK", left), quote("LIGHT", right)],
            }
        )
    return {"rows": rows, "versions": VERSIONS, "orders": 0}


def score(rows, lane):
    # Every arm gets the same out-of-band grants and revocations, including
    # policy-driven removals. No arm may use a cached result to issue an alert.
    counts = Counter()
    for index in range(2):
        previous = False
        cached = None
        for row in rows:
            grant = row["op"] in GRANTS
            action = (row["event"] or {}).get("action")
            trigger = {
                "product": grant or "product.updated" in row["topics"],
                "topic": grant or bool(row["topics"]),
                "topic_clock": grant or bool(row["topics"]) or row["expired"],
                "hooks": grant or row["edited"],
                "hooks_clock": grant or row["edited"] or row["expired"],
                "filtered": action == "recheck",
                "every": True,
            }[lane]
            fresh = row["permitted"] and trigger
            total = row["quotes"][index]["total"]
            valid = row["permitted"] and total is not None and total <= 100000
            if not row["permitted"] or (lane == "filtered" and action == "retire"):
                cached = None
            elif fresh:
                cached = total
            match = cached is not None and cached <= 100000
            counts["queries"] += fresh
            counts["eligible"] += valid
            counts["exact"] += valid and cached == total
            counts["stale_positive"] += match and not valid
            counts["openings"] += valid and not previous
            counts["found"] += valid and not previous and fresh
            previous = valid
    return dict(counts)


def audit(data, *, isolation=False):
    # Compare serialized values so a boolean cannot pass as 0/1. Fail closed on
    # extra fields (including raw coupon data), even in a row with no event.
    if json.dumps(data, sort_keys=True) != json.dumps(
        expected(EXTRA if isolation else PLAN), sort_keys=True
    ):
        raise ValueError("Unexpected synthetic coupon evidence")
    rows = data["rows"]
    return {
        lane: score(rows, lane)
        for lane in (
            "product",
            "topic",
            "topic_clock",
            "hooks",
            "hooks_clock",
            "filtered",
            "every",
        )
    }


if __name__ == "__main__":
    audit(json.loads(ISOLATION.read_bytes()), isolation=True)
    print(json.dumps(audit(json.loads(OUT.read_bytes())), indent=2))
