"""Compare two WooCommerce variations locally. No requests, writes or orders."""

import json
import re
import sys
from contextlib import nullcontext

SKU = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}")
MAX = 30_000_000
LIMIT = 65536
FIELDS = {"sku", "unit", "left"}


def check(ok):
    if not ok:
        raise ValueError("invalid input")


def number(value, lo, hi):
    check(type(value) is int and lo <= value <= hi)
    return value


def decimal(value):
    check(re.fullmatch(r"0|[1-9][0-9]{0,8}", value))
    return int(value)


def skus(names):
    check(type(names) is list and len(names) == 2)
    check(all(type(v) is str and SKU.fullmatch(v) for v in names))
    check(names[0].lower() != names[1].lower())
    return names


def unique(entries):
    obj = dict(entries)
    check(len(obj) == len(entries))
    return obj


def invalid(_):
    raise ValueError("invalid number")


def parse(raw):
    check(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=unique,
        parse_float=invalid,
        parse_constant=invalid,
    )


def evaluate(data, a, b, shipping, cap):
    qty = [number(n, 1, 2) for n in [a, b]]
    number(shipping, 0, MAX)
    number(cap, 1, MAX * 5)
    check(type(data) is dict and set(data) == {"items", "relation"})
    rel, rows = data["relation"], data["items"]
    check(rel in ("shared", "separate", "unknown"))
    check(type(rows) is list and len(rows) == 2)
    check(all(type(row) is dict and set(row) == FIELDS for row in rows))
    result = {"relation": rel, "skus": skus([row["sku"] for row in rows]), "qty": qty}
    if rel == "unknown":
        check(all(r["unit"] is r["left"] is None for r in rows))
        return {
            **result,
            "total": None,
            "need": None,
            "enough": None,
            "independent": None,
            "verdict": "review",
        }
    left = [number(row["left"], 0, 4) for row in rows]
    total = shipping + sum(
        n * number(row["unit"], 1, MAX) for n, row in zip(qty, rows, strict=True)
    )
    independent = left[0] >= a and left[1] >= b
    if rel == "shared":
        check(left[0] == left[1])
        requirement = [a + b]
        enough = left[0] >= a + b
    else:
        requirement = qty.copy()
        enough = independent
    return {
        **result,
        "total": total,
        "need": requirement,
        "enough": enough,
        "independent": independent,
        "verdict": "short" if not enough else "over" if total > cap else "possible",
    }


def replay(source, names, a, b, shipping, cap):
    """Reconstruct alert candidates from a contiguous local history, never issue one."""
    skus(names)
    previous = None
    shown = None
    last = None
    result = []
    volume = 0
    for rev, raw in enumerate(source, 1):
        volume += len(raw)
        check(rev <= 10000 and volume <= 8 * 1024 * 1024)
        row = parse(raw)
        check(type(row) is dict and set(row) == {"ms", "seq", "seller"})
        check(number(row["seq"], 1, 10000) == rev)
        ms = number(row["ms"], 0, 2**53 - 1)
        check(last is None or ms > last)
        record = evaluate(row["seller"], a, b, shipping, cap)
        check(record["skus"] == names)
        state, price = record["verdict"], record["total"]
        gap = last is not None and ms - last >= 3000
        if gap:
            previous = None
        drop = shown is not None and (gap or state != "possible" or price != shown)
        if drop:
            shown = None
        reason = None
        if state == "possible" and previous in ("short", "over"):
            reason = "return" if previous == "short" else "price"
            shown = price
        result.append(
            {
                "seq": rev,
                "ms": ms,
                "state": state,
                "open": reason,
                "withdraw": drop,
                "display": shown,
                "gap": gap,
            }
        )
        previous, last = state, ms
    check(result)
    return result


def main(args):
    replaying = args[:1] == ["--replay"]
    if replaying:
        _, path, first, second, *numbers = args
    else:
        path, *numbers = args
    check(len(numbers) == 4)
    prefs = list(map(decimal, numbers))
    with nullcontext(sys.stdin.buffer) if path == "-" else open(path, "rb") as file:
        if replaying:
            return replay(
                iter(lambda: file.readline(LIMIT + 1), b""), [first, second], *prefs
            )
        return evaluate(parse(file.read(LIMIT + 1)), *prefs)


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:]), separators=(",", ":")))
    except (ValueError, OSError, RecursionError, OverflowError, TypeError):
        sys.exit("입력을 확인하세요. compare.py seller.json 1 1 4000 196000")
