"""Compare a displayed delivered-price alert with a later OfferWatch Bulletin v1."""

import argparse
import json
import re
import sys

MAX_PRICE = 10**12 - 1
MAX_TIME = 4102444800
MAX_INPUT = 2 * 256 * 1024 + 1024
SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}")


def require(condition):
    if not condition:
        raise ValueError("Invalid bulletin")


def number(value, low=1, high=MAX_PRICE):
    require(type(value) is int and low <= value <= high)
    return value


def _rows(page):
    """Validate every row, including the ones outside the displayed SKU."""
    require(type(page) is dict and set(page) == {"v", "at", "next", "more", "items"})
    number(page["v"], 1, 1)
    at = number(page["at"], 1, MAX_TIME)
    if page["next"] is not None:
        number(page["next"], at + 1, MAX_TIME - 1)
    rows = page["items"]
    require(page["more"] is False and type(rows) is list and len(rows) <= 1000)
    result = {}
    skus = set()
    previous = 0
    for row in rows:
        require(type(row) is list and len(row) == 9)
        pid, sku, regular, live, fee, stock, sale, start, end = row
        previous = number(pid, previous + 1, 2147483647)
        require(type(sku) is str and SKU.fullmatch(sku) and sku.lower() not in skus)
        skus.add(sku.lower())
        number(fee, 0)
        number(regular, 1, MAX_PRICE - fee)
        number(live, 1, regular - 1)
        number(sale, live, live)
        require(type(stock) is bool)
        number(start, 1, at)
        number(end, at + 1, MAX_TIME)
        result[pid] = (sku, live + fee, stock, start, end)
    return result


def _compare(old, new, now_ms):
    """Zero means withdraw, a positive end shortens, and None preserves."""
    if new is None:
        return 0
    sku, total, stock, start, end = old
    new_sku, new_total, available, new_start, new_end = new
    if (
        not stock
        or not available
        or (sku, total, start) != (new_sku, new_total, new_start)
        or now_ms >= min(end, new_end) * 1000
    ):
        return 0
    return new_end if new_end < end else None


def compact(earlier, later):
    """Seller-side withdrawals and cuts against exactly one predecessor.

    Validate both complete snapshots before emitting anything. The caller must
    provide ordered, adjacent revisions and arrange recovery if a step is lost.
    """
    before = _rows(earlier)
    after = _rows(later)
    require(earlier["at"] <= later["at"])
    changes = []
    for pid, old in before.items():
        cut = _compare(old, after.get(pid), later["at"] * 1000)
        if cut is not None:
            changes.append([pid, cut])
    return changes


def classify(active, later, now_ms):
    """Return keep, shorten or close. Never authorize a new or extended display.

    Caller verifies source, sequence, freshness and consent. active is the one
    already displayed row with its current deadline. later is a complete update.
    Ties in the seller's whole-second timestamp require external ordering.
    """
    try:
        number(now_ms, 1, MAX_TIME * 1000)
        current = _rows(active)
        require(len(current) == 1)
        update = _rows(later)
        require(active["at"] <= later["at"] <= now_ms // 1000)
        (pid,) = current
        cut = _compare(current[pid], update.get(pid), now_ms)
    except ValueError:
        return "close"
    if cut is None:
        return "keep"
    return "close" if cut == 0 else "shorten"


def _unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def check(active, later, now_ms):
    decision = classify(active, later, now_ms)
    if decision == "close":
        return {"decision": decision}
    row = active["items"][0]
    end = next(r[8] for r in later["items"] if r[0] == row[0])
    return {"decision": decision, "until_ms": min(row[8], end) * 1000}


def _demo():
    row = [10, "CL-01", 120000, 95000, 5000, True, 95000, 100, 110]
    active = {"v": 1, "at": 100, "items": [row], "more": False, "next": None}

    def changed(items):
        return check(active, {**active, "at": 101, "items": items}, 101250)

    return {
        "extension": changed([row[:8] + [115]]),
        "shorter": changed([row[:8] + [105]]),
        "one_won_more": changed([row[:4] + [5001] + row[5:]]),
        "missing": changed([]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--demo", action="store_true", help="Run four offline examples")
    if parser.parse_args().demo:
        print(json.dumps(_demo(), indent=2))
        return 0
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        require(len(raw) <= MAX_INPUT)
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        require(type(doc) is dict and set(doc) == {"active", "later", "now_ms"})
        result = check(**doc)
    except (ValueError, RecursionError, OSError):
        result = {"decision": "close"}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
