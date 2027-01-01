"""Review one two-SKU public list locally before exporting to DailyWatch."""

import hashlib
import json
import re
import sys

from . import offerwatch_renew_dailywatch as unit

require = unit.require
# All separators are literal. Each tuple is (prefix, suffix, savings).
TERMS = (
    (
        ("Buy 2 item(s) for $", "", False),
        ("Buy 2 at $", "", False),
        ("Buy 2 to save $", "", True),
        ("2 For $", "", False),
        ("2 for $", "", False),
    ),
    (
        ("$", "任揀2件", False),
        ("買2件$", "", False),
        ("買2件慳$", "", True),
        ("買2件只需$", "", False),
    ),
    (
        ("$", "任拣2件", False),
        ("买2件$", "", False),
        ("买2件悭$", "", True),
        ("买2件只需$", "", False),
    ),
)
MONEY = r"((?:0|[1-9][0-9]{0,7})(?:\.[0-9]{1,2})?)"
PATTERNS = tuple(
    tuple(
        (re.compile(re.escape(prefix) + MONEY + re.escape(suffix)), save)
        for prefix, suffix, save in group
    )
    for group in TERMS
)


def parse(language, text):
    if type(text) is not str or not 1 <= len(text) <= 256:
        return None
    for rule, (pattern, save) in enumerate(PATTERNS[language]):
        if match := pattern.fullmatch(text):
            amount = match[1]
            dollars, _, fraction = amount.partition(".")
            cents = int(dollars) * 100 + int(fraction.ljust(2, "0"))
            if cents > 0:
                return save, cents, rule, amount
    return None


def interpret(price, readings):
    if not readings or any(r is None for r in readings):
        return "hold", None
    if len({r[:2] for r in readings}) != 1:
        return "conflict", None
    saving, amount = readings[0][:2]
    total = price * 2 - amount if saving else amount
    if not price < total <= price * 2:
        return "range", None
    return "review", total


def evaluate(price, en, hant, hans):
    if type(price) is not int or not 1 <= price <= unit.MAX:
        return "hold", None
    return interpret(price, [parse(i, t) for i, t in enumerate((en, hant, hans))])


def encode(data):
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def inspect(event):
    unit.fields(event, "day shop skus price_minor offers")
    d = unit.day(event["day"])
    shop = unit.tag(event["shop"])
    codes = event["skus"]
    require(
        type(codes) is list
        and len(codes) == 2
        and unit.tag(codes[0]) != unit.tag(codes[1])
    )
    prices = event["price_minor"]
    require(type(prices) is list and len(prices) == 2)
    a, b = (unit.number(v, 1, unit.MAX) for v in prices)
    offers = event["offers"]
    require(type(offers) is list and len(offers) == 2)
    for v in offers:
        require(
            v is None
            or type(v) is list
            and (
                not v
                or len(v) == 3
                and all(type(s) is str and len(s.encode()) <= 256 for s in v)
            )
        )
    state, total = "hold", None
    if offers[1] == [] and offers[0] is not None:
        state, total = evaluate(a, *offers[0]) if offers[0] else ("review", 2 * a)
    result = {"day": event["day"], "state": state, "two_minor": total}
    if total:
        result["basket_minor"] = total + b
        result["id"] = hashlib.sha256(
            encode(["OfferCheck.1", event, total])
        ).hexdigest()
    return (shop, *codes), d, result


def read(reader, *, validate=inspect):
    rows = []
    prior = 0
    scope = None
    size = 0
    while line := reader.readline(65537):
        size += len(line)
        require(size <= unit.LIMIT and len(rows) < 5000)
        event = unit.decode(line)
        key, stamp, review = validate(event)
        if scope is None:
            scope = key
        require(key == scope and stamp > prior)
        prior = stamp
        rows.append((event, review))
    require(rows)
    return rows


def export(rows, approved, *, validate=inspect):
    require(type(approved) is list and 0 < len(approved) <= len(rows))
    require(all(type(k) is str and re.fullmatch(r"[a-f0-9]{64}", k) for k in approved))
    remaining = set(approved)
    require(len(remaining) == len(approved))
    lines = [unit.HEADER + ",two_minor"]
    scope = None
    last = 0
    for event, meta in rows:
        key, stamp, fresh = validate(event)
        if scope is None:
            scope = key
        require(key == scope and stamp > last and encode(fresh) == encode(meta))
        last = stamp
        if meta.get("id") not in remaining:
            continue
        remaining.remove(meta["id"])
        shop = event["shop"]
        sku_a, sku_b = event["skus"]
        day = meta["day"]
        a, b = event["price_minor"]
        lines.extend(
            [
                f"{day},{shop},{sku_a},{a},{meta['two_minor']}",
                f"{day},{shop},{sku_b},{b},",
            ]
        )
    require(not remaining)
    raw = ("\n".join(lines) + "\n").encode()
    require(len(raw) <= unit.LIMIT)
    return raw


def process(args, reader, validate):
    rows = read(reader, validate=validate)
    if args == ["review"]:
        return b"".join(encode(meta) + b"\n" for _, meta in rows)
    require(len(args) == 2 and args[0] == "convert")
    with open(args[1], "rb") as f:
        raw = f.read(unit.LIMIT + 1)
    require(0 < len(raw) <= unit.LIMIT)
    approved = json.loads(raw.decode("utf-8"))
    return export(rows, approved, validate=validate)


def main(args, reader):
    return process(args, reader, inspect)


def run():
    try:
        sys.stdout.buffer.write(main(sys.argv[1:], sys.stdin.buffer))
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, OSError):
        sys.exit("hold")


if __name__ == "__main__":
    run()
