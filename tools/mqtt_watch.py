"""Public synthetic KRW notices and a small per-item receiver. No network I/O."""

import json
import re


def check(ok):
    if not ok:
        raise ValueError("Expected one bounded, versioned public demonstration notice.")


def validate(item):
    check(type(item) is dict and set(item) == {"sku", "rev", "state", "amount", "end"})
    sku = item["sku"]
    check(type(sku) is str and re.fullmatch(r"[A-Z][A-Z0-9_-]{0,31}", sku))
    for field in ("rev", "end", "amount"):
        check(type(item[field]) is int and 0 <= item[field] < 2**53)
    check(item["rev"] and item["end"])
    check(item["state"] in ("live", "withdrawn"))
    check((item["amount"] == 0) == (item["state"] == "withdrawn"))


def encode(item):
    validate(item)
    return json.dumps(item, separators=(",", ":"), sort_keys=True).encode("ascii")


def decode(body):
    check(type(body) is bytes and 0 < len(body) <= 256)

    def one(pairs):
        result = dict(pairs)
        check(len(result) == len(pairs))
        return result

    value = json.loads(body.decode("ascii"), object_pairs_hook=one)
    validate(value)
    return value


def notice(rev, amount, end, sku="LAMP"):
    return {
        "sku": sku,
        "rev": rev,
        "state": "live" if amount else "withdrawn",
        "amount": amount,
        "end": end,
    }


class Board:
    """Single writer for a bounded set of public topics, one seller in this exercise."""

    def __init__(self, skus):
        self.allowed = frozenset(skus)
        self.items = {}

    def accept(self, sku, body):
        check(sku in self.allowed)
        item = decode(body)
        check(sku == item["sku"])
        last = self.items.get(sku)
        if last and last["rev"] >= item["rev"]:
            check(last["rev"] != item["rev"] or last == item)
            return False
        self.items[sku] = item
        return True

    def candidate(self, sku, ceiling, now):
        check(all(type(x) is int and 0 <= x < 2**53 for x in (ceiling, now)))
        item = self.items.get(sku)
        return bool(
            item
            and item["state"] == "live"
            and item["end"] > now
            and item["amount"] <= ceiling
        )
