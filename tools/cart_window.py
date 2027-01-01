"""Offline decision support for one approved WooCommerce guest quote. No delivery."""

import argparse
import json
import re
import sqlite3
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1] / "examples/window/demo.json"
AGE = 3


def number(n, minimum=0):
    return type(n) is int and minimum <= n < 10**12


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def allowed(watch, now, display):
    """Only a local host supplies consent, identity, time, and expected request token."""
    return (
        type(watch) is dict
        and watch.get("active") is True
        and number(now)
        and number(display, now)
        and matches("[a-z0-9-]{1,48}", watch.get("permission"))
        and matches("[a-z0-9][a-z0-9-]{0,39}", watch.get("campaign"))
        and matches(
            "[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
            watch.get("instance"),
        )
        and matches("[A-Za-z0-9_.-]{1,64}", watch.get("sku"))
        and matches("[0-9a-f]{32}", watch.get("expected"))
        and all(number(watch.get(k), 1) for k in ("id", "start", "expires", "budget"))
        and number(watch.get("lead"))
        and watch["start"] <= now
        and display + max(1, watch["lead"]) <= watch["expires"]
    )


def within_budget(watch, data):
    """The trusted adapter already checks the empty cart, KR destination and rate."""
    q = data.get("quote")
    return (
        type(q) is dict
        and q.get("status") == "ready"
        and q.get("currency") == "KRW"
        and q.get("sku") == watch["sku"]
        and q.get("coupon_applied") is False
        and all(
            number(q.get(k))
            for k in ("total", "shipping", "tax", "discount", "decimals", "count")
        )
        and (q["count"], q["decimals"], q["discount"]) == (1, 0, 0)
        and number(data.get("line_id"), 1)
        and data["line_id"] == watch["id"]
        and number(data.get("unit"), 1)
        and data["unit"] + q["shipping"] + q["tax"] == q["total"] <= watch["budget"]
    )


def evaluate(watch, data, now, display):
    """Clock at receipt and planned display are independent of the merchant."""
    if not allowed(watch, now, display):
        return "permission"
    if type(data) is not dict or not within_budget(watch, data):
        return "cart"
    line = data.get("window")
    if type(line) is not dict or set(line) != {
        "from",
        "until",
        "campaign",
        "instance",
        "check",
        "read",
    }:
        return "unverified"
    if not all(number(line[k], 1) for k in ("from", "until", "read")):
        return "unverified"
    if (
        line["check"] != watch["expected"]
        or not number(data.get("request"))
        or not now - AGE <= data["request"] <= line["read"] <= now
        or line["read"] < line["from"]
    ):
        return "stale"
    if (
        line["campaign"] != watch["campaign"]
        or line["instance"] != watch["instance"]
        or line["from"] != watch["start"]
    ):
        return "campaign"
    if display + max(1, watch["lead"]) > line["until"]:
        return "late"
    return "candidate"


def reserve(db, watch, data, now, display):
    """At most one local candidate per host-scoped permission, including after restart."""
    result = evaluate(watch, data, now, display)
    if result != "candidate":
        return {"status": result}
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS decided (permission TEXT PRIMARY KEY)")
        cur = db.execute(
            "INSERT OR IGNORE INTO decided VALUES (?)", (watch["permission"],)
        )
        if not cur.rowcount:
            return {"status": "duplicate"}
    return {
        "status": result,
        "total_krw": data["quote"]["total"],
        "seconds_left": min(watch["expires"], data["window"]["until"]) - display,
    }


def main():
    demo = json.loads(DEMO.read_bytes())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "case", choices=sorted(demo["cases"]), nargs="?", default="extend"
    )
    parser.add_argument(
        "--ledger", type=Path, help="optional local SQLite exercise file"
    )
    args = parser.parse_args()
    db = sqlite3.connect(args.ledger or ":memory:")
    try:
        item = demo["cases"][args.case]
        print(json.dumps(reserve(db, **item)))
    finally:
        db.close()


if __name__ == "__main__":
    main()
