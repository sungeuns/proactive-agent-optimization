"""Offline experiment for refreshing one trusted public ow-lab/1 price list."""

import argparse
import gzip
import time
from pathlib import Path

from .woo_list import FORMAT, Invalid, encode, identifier, unpack
from .woo_watch import load, positive

CHANGE = "ow-change/1"
FIELDS = {"format", "base", "target", "observed", "until", "mode", "rows"}


def packed(doc):
    return gzip.compress(encode(doc).encode("ascii"), compresslevel=6, mtime=0)


def ordered(doc):
    by_id = unpack(doc)
    if list(by_id) != sorted(by_id):
        raise Invalid("expected increasing product IDs")
    return by_id


def next_in_market(old, new):
    if old["market"] != new["market"] or old["observed"] >= new["observed"]:
        raise Invalid("market changed or observation did not advance")


def make(old, new):
    """Use fresh seller observations only. Ties favor an independent full list."""
    ordered(old)
    current = ordered(new)
    next_in_market(old, new)
    # Number removals against the *original* immutable order. Never send a
    # formerly listed SKU, price or product ID just to withdraw that row.
    removed = []
    changes = []
    for number, (key, sku, price, available) in enumerate(old["items"], 1):
        if key not in current:
            removed.append(number)
            continue
        name, amount, stock = current[key]
        if sku != name:
            return new
        if price != amount or bool(available) != stock:
            changes.append([key, amount, int(stock)])
    if len(old["items"]) - len(removed) != len(current):
        return new
    patch = {
        "format": CHANGE,
        "base": identifier(old),
        "target": identifier(new),
        "observed": new["observed"],
        "until": new["until"],
        "mode": "changes",
        "rows": changes,
    }
    if removed:
        patch["remove"] = removed
    vector = patch | {"mode": "values", "rows": [r[2:] for r in new["items"]]}
    return min((new, patch, vector), key=lambda candidate: len(packed(candidate)))


def replace_values(old, patch):
    if set(patch) not in (FIELDS, FIELDS | {"remove"}) or patch["base"] != identifier(
        old
    ):
        raise Invalid("incomplete update or different base")
    remove = patch.get("remove", [])
    if (
        type(remove) is not list
        or ("remove" in patch and not remove)
        or len(remove) >= len(old["items"])
        or not all(positive(i) and i <= len(old["items"]) for i in remove)
        or sorted(set(remove)) != remove
    ):
        raise Invalid("invalid withdrawal positions")
    positions = set(remove)
    values = patch["rows"]
    if type(values) is not list or len(values) > len(old["items"]):
        raise Invalid("invalid update length")
    items = [row.copy() for i, row in enumerate(old["items"], 1) if i not in positions]
    if patch["mode"] == "values":
        if len(values) != len(items):
            raise Invalid("incomplete price column")
        for row, pair in zip(items, values, strict=True):
            if type(pair) is not list or len(pair) != 2:
                raise Invalid("invalid price pair")
            row[2:] = pair
    elif patch["mode"] == "changes":
        indexed = {r[0]: r for r in items}
        previous = 0
        for row in values:
            if type(row) is not list or len(row) != 3:
                raise Invalid("invalid price change")
            key, amount, state = row
            if not positive(key) or key <= previous or key not in indexed:
                raise Invalid("unknown, repeated or out-of-order ID")
            indexed[key][2:] = [amount, state]
            previous = key
    else:
        raise Invalid("unknown change mode")
    new = old | {"observed": patch["observed"], "until": patch["until"], "items": items}
    ordered(new)
    if patch["target"] != identifier(new):
        raise Invalid("inconsistent reconstructed list")
    return new


def restore(old, message, market, now, max_age):
    """Return only complete fresh observations. A prior list may serve solely as a base."""
    if type(message) is not dict or not positive(now) or not positive(max_age):
        raise Invalid("invalid message or clock")
    if old is not None:
        ordered(old)
    if message.get("format") == CHANGE:
        if old is None:
            raise Invalid("missing base, request full list")
        new = replace_values(old, message)
    elif message.get("format") == FORMAT:
        ordered(message)
        new = message
    else:
        raise Invalid("unknown refresh format")
    if old is not None:
        next_in_market(old, new)
    if new["market"] != market or not new["observed"] <= now < min(
        new["until"], new["observed"] + max_age
    ):
        raise Invalid("wrong market, expired or future observation")
    return new


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid inputs. See python3 -m tools.woo_delta --help.\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(required=True, dest="operation")
    write = sub.add_parser(
        "make", help="compare two complete local observations", allow_abbrev=False
    )
    write.add_argument("base", type=Path)
    write.add_argument("current", type=Path)
    stats = sub.add_parser(
        "compare",
        help="report gzip body sizes and churn without any product identifiers",
        allow_abbrev=False,
    )
    stats.add_argument("base", type=Path)
    stats.add_argument("current", type=Path)
    read = sub.add_parser(
        "restore",
        help="validate an update and reconstruct a public list",
        allow_abbrev=False,
    )
    read.add_argument("message", type=Path)
    read.add_argument("--base", type=Path)
    read.add_argument("--market", required=True)
    read.add_argument("--at", type=int, help="replay time in Unix seconds")
    read.add_argument("--max-age", type=int, required=True)
    args = parser.parse_args()
    try:
        old = load(args.base) if args.base else None
        if args.operation in ("make", "compare"):
            current = load(args.current)
            result = make(old, current)
            if args.operation == "compare":
                left, right = unpack(old), unpack(current)
                shared = left.keys() & right.keys()
                result = {
                    "mode": result.get("mode", "full"),
                    "previous_rows": len(left),
                    "current_rows": len(right),
                    "withdrawn_ids": len(left) - len(shared),
                    "added_ids": len(right) - len(shared),
                    "changed_existing_rows": sum(left[k] != right[k] for k in shared),
                    "full_gzip_bytes": len(packed(current)),
                    "update_gzip_bytes": len(packed(result)),
                }
        else:
            now = args.at if args.at is not None else int(time.time())
            result = restore(old, load(args.message), args.market, now, args.max_age)
        print(encode(result))
    except Invalid as exc:
        parser.exit(2, "Rejected (" + str(exc) + ").\n")


if __name__ == "__main__":
    main()
