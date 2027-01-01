"""Audit local campaign revisions or preview one historical synthetic notice."""

import argparse
import json
from pathlib import Path

from tools.perks import parse, rank, render, validate

from .perk_native import VERSIONS

OUT = Path(__file__).resolve().parents[1] / "results/resend-source.json"
# Independent expected results. The final three amounts are discount, delivery, paid.
# N is a quiet batch, X retires the previous notice, and P publishes the final terms.
PLAN = [
    ("setup", "N", 0, 0, 0, 0, 15, 15, 110),
    ("first", "P", 0, 0, 0, 0, 15, 15, 110),
    ("free_on", "P", 1, 1, 1, 0, 15, 0, 95),
    ("internal", "N", 3, 1, 0, 0, 15, 0, 95),
    ("bounce", "N", 2, 2, 2, 1, 15, 0, 95),
    ("combo", "P", 3, 3, 3, 2, 10, 0, 100),
    ("over_minimum", "P", 1, 1, 1, 0, None, None, None),
    ("eligible", "P", 1, 1, 1, 0, 10, 0, 100),
    ("wrong_item", "X", 1, 1, 1, 0, None, None, None),
    ("restored", "N", 1, 0, 0, 0, 10, 0, 100),
    ("reconfirm", "P", 0, 0, 0, 0, 10, 0, 100),
    ("private_end", "X", 2, 2, 2, 1, None, None, None),
    ("lifted", "N", 1, 0, 0, 0, 10, 0, 100),
    ("confirm_again", "P", 0, 0, 0, 0, 10, 0, 100),
    ("withdraw", "X", 0, 0, 0, 0, 10, 0, 100),
    ("closed", "N", 1, 0, 0, 0, 25, 0, 85),
    ("second", "P", 0, 0, 0, 0, 21, 15, 104),
    ("second_free", "P", 1, 1, 1, 0, 21, 0, 89),
    ("second_remove", "P", 1, 1, 1, 0, 21, 15, 104),
    ("expired", "X", 1, 1, 1, 0, None, None, None),
    ("renewed", "N", 1, 0, 0, 0, 21, 15, 104),
]


def expected_doc(name):
    second = name.startswith("second")
    minimum = {
        "over_minimum": 110001,
        "eligible": 110000,
        "reconfirm": 110000,
        "confirm_again": 110000,
    }.get(name, 1000)
    amount = 21000 if second else (15000 if name in ("first", "free_on") else 10000)
    return {
        "sku": "LAMP",
        "public_approved": True,
        "shipping": 15000,
        "threshold": 100000,
        "price": 110000,
        "until": "2036-02-01T00:00:00Z" if second else "2035-02-01T00:00:00Z",
        "coupons": [
            {
                "sku": "LAMP",
                "code": "one" if second else "save10",
                "kind": "fixed_cart",
                "amount": amount,
                "minimum": minimum,
                "free": name in {"free_on", "confirm_again", "second_free"},
            }
        ],
    }


def expected():
    rows = []
    revision = 0
    for (
        name,
        action,
        saves,
        touched,
        immediate,
        obsolete,
        discount,
        delivery,
        total,
    ) in PLAN:
        revision += action != "N"
        cart = {
            "count": 0,
            "coupon_applied": False,
            "status": "coupon_rejected",
            "currency": None,
            "decimals": None,
            "sku": None,
            "discount": None,
            "shipping": None,
            "total": None,
            "tax": None,
        }
        if total is not None:
            cart = {
                "count": 1,
                "coupon_applied": True,
                "status": "ready",
                "currency": "KRW",
                "decimals": 0,
                "sku": "LAMP",
                "discount": discount * 1000,
                "shipping": delivery * 1000,
                "total": total * 1000,
                "tax": 0,
            }
        rows.append(
            {
                "name": name,
                "action": {"P": "publish", "X": "retire", "N": "quiet"}[action],
                "revision": revision,
                "saves": saves,
                "touched": touched,
                "immediate": immediate,
                "obsolete": obsolete,
                "doc": expected_doc(name) if action == "P" else None,
                "cart": cart,
            }
        )
    return {"rows": rows, "orders": 0, "versions": VERSIONS}


def audit(trace):
    if json.dumps(expected(), sort_keys=True) != json.dumps(trace, sort_keys=True):
        raise ValueError("Unexpected campaign observation")
    rows = trace["rows"]
    check = 0
    for row in rows:
        doc = row["doc"]
        if doc is None:
            continue
        validate(doc)
        for typed in (False, True):
            if parse(render(doc, typed), typed) != doc:
                raise ValueError("Disclosure changed")
        rule = doc["coupons"][0]
        prefs = {
            "synthetic_approved": True,
            "sku": "LAMP",
            "allowed": [rule["code"]],
            "ceiling": 200000,
            "expires": doc["until"],
        }
        found = rank(doc, prefs, "2030-01-01T00:00:00Z")["candidates"]
        cart = row["cart"]
        wanted = (
            []
            if cart["total"] is None
            else [
                {
                    "code": rule["code"],
                    "estimate": cart["total"],
                    "discount": cart["discount"],
                    "shipping": cart["shipping"],
                }
            ]
        )
        if found != wanted:
            raise ValueError("Disclosure and independent cart disagree")
        check += cart["total"] is not None and cart["total"] <= 100000
    return {
        **{
            k: sum(row[k] for row in rows)
            for k in ("saves", "touched", "immediate", "obsolete")
        },
        **{
            k: sum(row["action"] == k for row in rows)
            for k in ("publish", "retire", "quiet")
        },
        "edit_events": sum(
            row["saves"] > 0 and row["action"] != "quiet" for row in rows
        ),
        "within_ceiling": check,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--preview", choices=[n for n, a, *_ in PLAN if a == "P"])
    cli.add_argument("--typed", action="store_true")
    opts = cli.parse_args()
    log = json.loads(OUT.read_bytes())
    totals = audit(log)
    if opts.preview:
        row = next(r for r in log["rows"] if r["name"] == opts.preview)
        print(render(row["doc"], opts.typed))
    else:
        print(json.dumps(totals, indent=2))
