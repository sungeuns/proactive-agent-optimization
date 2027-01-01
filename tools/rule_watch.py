"""Apply one public notice to approved synthetic local watches. No checkout or sending."""

import argparse
import json
import re
from pathlib import Path

from . import rule_notice as notice
from .basket_choice import estimate, money, require, unique
from .shipping_update import public_code


def validate_local(local):
    require(
        type(local) is dict
        and set(local)
        == {"synthetic_approved", "active_rule", "group", "scope", "watches"}
    )
    require(local["synthetic_approved"] is True and local["active_rule"] is True)
    public_code(local["group"])
    scope, watches = local["scope"], local["watches"]
    require(type(scope) is list and 1 <= len(scope) <= notice.MAX_ITEMS)
    for sku in scope:
        public_code(sku)
    allowed = set(scope)
    require(len(scope) == len(allowed))
    require(type(watches) is dict and 1 <= len(watches) <= 10000)
    for key, row in watches.items():
        require(type(key) is str and re.fullmatch(r"W[1-9][0-9]{0,5}", key))
        require(type(row) is dict and set(row) == {"sku", "discount", "cap"})
        public_code(row["sku"])
        require(row["sku"] in allowed)
        money(row["discount"], 1)
        money(row["cap"])
    return allowed


def matches(watches, doc):
    # Reprice both snapshots. A rule-only difference can miss SKU price changes.
    return {
        key
        for key, row in watches.items()
        if estimate(doc["prices"][row["sku"]], row["discount"], doc["rule"])["use"]
        <= row["cap"]
    }


def compare(local, previous, body):
    """Never return a partial set on malformed inputs, gaps or scope changes."""
    try:
        allowed = validate_local(local)
        current = notice.apply(previous, body)
        require(current is not None and local["group"] == previous["group"])
        if previous["prices"].keys() != allowed or current["prices"].keys() != allowed:
            return {"status": "reconfirm"}
        before = matches(local["watches"], previous)
        if current == previous:
            return {"status": "unchanged"}
        require(current["rev"] == previous["rev"] + 1)
        after = matches(local["watches"], current)
        return {
            "status": "updated",
            "from_rev": previous["rev"],
            "to_rev": current["rev"],
            "candidates": sorted(after),
            "entered": sorted(after - before),
            "left": sorted(before - after),
        }
    except (ValueError, RecursionError):
        return {"status": "refresh"}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("local", type=Path)
    cli.add_argument("previous", type=Path)
    cli.add_argument("notice", type=Path)
    args = cli.parse_args()
    try:
        local = json.loads(notice.text(args.local), object_pairs_hook=unique)
        previous = notice.snapshot(args.previous)
        body = notice.text(args.notice).removesuffix("\n").removesuffix("\r")
        result = compare(local, previous, body)
    except (OSError, ValueError, RecursionError):
        result = {"status": "refresh"}
    print(json.dumps(result, indent=2))
    if result["status"] in ("refresh", "reconfirm"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
