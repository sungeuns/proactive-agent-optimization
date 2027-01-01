"""Build and replay public, single-zone rule notices. Offline, no user fields or sending."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from .basket_choice import money, unique
from .offer_line import SKU
from .shipping_update import public_code

LIMIT = 1 << 20
MAX_ITEMS = 1000
BASIS = {"before": True, "after": False}
HEAD = "Group {group} | KR | Revision {rev} | Delivery KRW {fee} | Free from KRW {minimum} {basis} coupon"
HEADER = re.compile(
    HEAD.replace("|", r"\|").format(
        group="(" + SKU.pattern + ")",
        rev="([1-9][0-9]{0,8})",
        fee="([1-9][0-9]{0,8})",
        minimum="([1-9][0-9]{0,8})",
        basis="(before|after)",
    )
)
ROW = re.compile("SKU (" + SKU.pattern + r") \| KRW ([1-9][0-9]{0,8})")
LINK = re.compile(r"From ([1-9][0-9]{0,8}) ([a-f0-9]{64}) To ([a-f0-9]{64})")


def require(condition):
    if not condition:
        raise ValueError("Check this single-zone public snapshot or notice")


def validate(doc):
    require(type(doc) is dict and set(doc) == {"group", "rev", "rule", "prices"})
    public_code(doc["group"])
    money(doc["rev"], 1)
    rule = doc["rule"]
    require(type(rule) is dict and set(rule) == {"fee", "minimum", "before_coupon"})
    money(rule["fee"], 1)
    money(rule["minimum"], 1)
    require(type(rule["before_coupon"]) is bool)
    require(type(doc["prices"]) is dict and 1 <= len(doc["prices"]) <= MAX_ITEMS)
    for key, price in doc["prices"].items():
        public_code(key)
        money(price, 1)
    return doc


def fingerprint(doc):
    """A continuity check for complete public data. Does not authenticate a merchant."""
    return hashlib.sha256(
        json.dumps(validate(doc), sort_keys=True, separators=(",", ":")).encode("ascii")
    ).hexdigest()


def render(doc, previous=None):
    validate(doc)
    r = doc["rule"]
    words = [
        HEAD.format(
            group=doc["group"],
            rev=doc["rev"],
            fee=r["fee"],
            minimum=r["minimum"],
            basis="before" if r["before_coupon"] else "after",
        )
    ]
    values = doc["prices"]
    if previous is not None:
        validate(previous)
        require(doc["group"] == previous["group"] and doc["rev"] == previous["rev"] + 1)
        require(values.keys() == previous["prices"].keys())
        words.append(
            f"From {previous['rev']} {fingerprint(previous)} To {fingerprint(doc)}"
        )
        values = {k: v for k, v in values.items() if v != previous["prices"][k]}
    else:
        words.append(f"Complete {fingerprint(doc)}")
    words.extend(f"SKU {key} | KRW {price}" for key, price in sorted(values.items()))
    return "\n".join(f"<p>{word}</p>" for word in words)


def apply(previous, body):
    """Return an updated public snapshot, or None when a fresh snapshot is needed."""
    validate(previous)
    require(type(body) is str and body.isascii() and 0 < len(body) <= LIMIT)
    lines = body.split("\n")
    require(
        2 <= len(lines) <= MAX_ITEMS + 2
        and all(x.startswith("<p>") and x.endswith("</p>") for x in lines)
    )
    head, link, *rows = [x[3:-4] for x in lines]
    m = HEADER.fullmatch(head)
    require(m is not None and m[1] == previous["group"])
    rev = int(m[2])
    rule = {"fee": int(m[3]), "minimum": int(m[4]), "before_coupon": BASIS[m[5]]}
    edits = {}
    for line in rows:
        pair = ROW.fullmatch(line)
        require(pair is not None and pair[1] not in edits)
        public_code(pair[1])
        edits[pair[1]] = int(pair[2])
    patch = LINK.fullmatch(link)
    if patch:
        require(rev == int(patch[1]) + 1)
        if rev < previous["rev"]:
            return previous
        if rev == previous["rev"]:
            require(
                patch[3] == fingerprint(previous)
                and previous["rule"] == rule
                and all(previous["prices"].get(k) == p for k, p in edits.items())
            )
            return previous
        if int(patch[1]) != previous["rev"] or patch[2] != fingerprint(previous):
            return None
        require(edits.keys() <= previous["prices"].keys())
        prices = previous["prices"] | edits
    else:
        prices = edits
    current = {"group": m[1], "rev": rev, "rule": rule, "prices": prices}
    require(body == render(current, previous if patch else None))
    if rev <= previous["rev"]:
        require(rev < previous["rev"] or current == previous)
        return previous
    return current


def text(path):
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT)
    return raw.decode("ascii")


def snapshot(path):
    return validate(json.loads(text(path), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    make = commands.add_parser("publish", allow_abbrev=False)
    make.add_argument("current", type=Path)
    make.add_argument("--previous", type=Path)
    read = commands.add_parser("apply", allow_abbrev=False)
    read.add_argument("previous", type=Path)
    read.add_argument("notice", type=Path)
    args = parser.parse_args()
    try:
        old = snapshot(args.previous) if args.previous else None
        if args.action == "publish":
            print(render(snapshot(args.current), old))
            return
        result = apply(old, text(args.notice).removesuffix("\n").removesuffix("\r"))
        if result is None:
            print('{"status":"refresh"}')
        else:
            print(
                json.dumps(
                    {
                        "status": "unchanged" if result == old else "updated",
                        "snapshot": result,
                    },
                    indent=2,
                )
            )
    except (ValueError, RecursionError, OSError):
        parser.error(
            "Rejected. Check the public template or request a fresh authorized snapshot."
        )


if __name__ == "__main__":
    main()
