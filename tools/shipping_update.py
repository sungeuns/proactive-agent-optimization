"""Publish a public shipping fragment or rehearse one synthetic watch offline."""

import argparse
import json
import re
from pathlib import Path

from .basket_choice import estimate, money, unique
from .offer_line import SKU

AMOUNTS = ("rev", "price", "fee", "minimum")
POSITIVE = r"[1-9][0-9]{0,5}"
LINE = (
    "SKU {sku} | Update {rev} | Price KRW {price} | Delivery KRW {fee} | "
    "Free from KRW {minimum} {basis} coupon"
)
TAG = (
    '<p data-sku="{sku}" data-rev="{rev}" data-price-krw="{price}" '
    'data-fee-krw="{fee}" data-min-krw="{minimum}" data-basis="{basis}">'
)
WEEK = 604800000


def require(test):
    if not test:
        raise ValueError("Check the complete approved synthetic shipping sample.")


def public_code(sku):
    require(type(sku) is str and len(sku) <= 48 and SKU.fullmatch(sku))


def integer(value, low, high):
    require(type(value) is int and low <= value <= high)


def html(sku, record, typed=False):
    """Only allow public fields and fixed literal markup in either format."""
    public_code(sku)
    require(type(typed) is bool)
    require(type(record) is dict and set(record) == {*AMOUNTS, "basis"})
    for key in AMOUNTS:
        integer(record[key], 1, 999999)
    require(record["basis"] in ("before", "after"))
    return ((TAG if typed else "<p>") + LINE + "</p>").format(sku=sku, **record)


def parse(sku, fragment):
    """Match the entire decoded body, including the human-readable values."""
    public_code(sku)
    require(type(fragment) is str and 0 < len(fragment) <= 512)
    fields = {name: f"({POSITIVE})" for name in AMOUNTS}
    fields["basis"] = "(before|after)"
    typed = not fragment.startswith("<p>")
    template = TAG if typed else "<p>" + LINE.replace("|", r"\|")
    match = re.match(template.format(sku=sku, **fields), fragment)
    require(match is not None)
    record = dict(zip((*AMOUNTS, "basis"), match.groups(), strict=True))
    for key in AMOUNTS:
        record[key] = int(record[key])
    require(fragment == html(sku, record, typed))
    return record


def replay(data):
    """Return maximum checks before any successful quote. No future labels."""
    require(
        type(data) is dict
        and set(data)
        == {
            "synthetic_approved",
            "active_rule",
            "sku",
            "discount",
            "limit",
            "until",
            "revoked",
            "offset",
            "budget",
            "events",
        }
    )
    require(data["synthetic_approved"] is True and data["active_rule"] is True)
    public_code(data["sku"])
    limit, discount = money(data["limit"], 1), money(data["discount"], 1)
    stop, offset, budget = data["until"], data["offset"], data["budget"]
    integer(stop, 1, WEEK)
    integer(offset, 0, 999)
    integer(budget, 1, 2048)
    if data["revoked"] is not None:
        integer(data["revoked"], 0, stop)
        stop = data["revoked"]
    events = data["events"]
    require(type(events) is list and len(events) <= 2048)
    known, slots = {}, {}
    last, highest = 0, 0
    counts = {"duplicate": 0, "older": 0, "closed": 0, "superseded": 0}
    for event in events:
        require(type(event) is dict and set(event) == {"read", "html"})
        integer(event["read"], last, WEEK)
        last = event["read"]
        r = parse(data["sku"], event["html"])
        rev = r["rev"]
        require(discount < r["price"])
        if rev in known:
            require(known[rev] == r)
            counts["duplicate"] += 1
            continue
        known[rev] = r
        if rev < highest:
            counts["older"] += 1
            continue
        highest = rev
        at = offset + ((last - offset + 999) // 1000) * 1000
        if at >= stop:
            counts["closed"] += 1
            continue
        if at in slots:
            counts["superseded"] += 1
        # A later public value displaces a candidate in this same decision slot.
        slots[at] = r
    plans = {"all": [], "plausible": []}
    for at, r in slots.items():
        terms = {
            "fee": r["fee"],
            "minimum": r["minimum"],
            "before_coupon": r["basis"] == "before",
        }
        potential = estimate(r["price"], discount, terms)["use"] <= limit
        for key, checks in plans.items():
            if len(checks) < budget and (key == "all" or potential):
                checks.append({"rev": r["rev"], "at": at})
    return {
        **plans,
        "checks": {key: len(checks) for key, checks in plans.items()},
        "ignored": counts,
        "missing_to_highest": highest - len(known),
    }


def read(path, limit):
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    require(len(raw) <= limit)
    return raw.decode("utf8")


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = cli.add_subparsers(dest="command", required=True)
    seller = commands.add_parser("publish", allow_abbrev=False)
    for field in ("sku", *AMOUNTS, "basis"):
        seller.add_argument(field)
    seller.add_argument("--typed", action="store_true")
    seller.add_argument("--receipt", type=Path, help="complete approved test fragment")
    seller.add_argument("--synthetic-approved", action="store_true")
    agent = commands.add_parser("replay", allow_abbrev=False)
    agent.add_argument("input", type=Path)
    args = cli.parse_args()
    try:
        if args.command == "replay":
            raw = read(args.input, 1 << 20)
            print(
                json.dumps(replay(json.loads(raw, object_pairs_hook=unique)), indent=2)
            )
            return
        require(args.synthetic_approved == (args.receipt is not None))
        record = {"basis": args.basis}
        for key in AMOUNTS:
            value = getattr(args, key)
            require(re.fullmatch(POSITIVE, value))
            record[key] = int(value)
        body = html(args.sku, record, args.typed)
        if args.receipt is None:
            print(body)
        else:
            sample = read(args.receipt, 514)
            require(sample in (body, body + "\n", body + "\r\n"))
            print("Exact fragment match. Sender, checkout and display unverified.")
    except (OSError, ValueError, RecursionError):
        cli.error("Check public fields, approval and the complete synthetic sample.")


if __name__ == "__main__":
    main()
