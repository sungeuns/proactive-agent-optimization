"""Rehearse disclosed coupons for one explicitly authorized item. No sending or checkout."""

import argparse
import json
import re
from pathlib import Path

from .basket_choice import money, unique
from .shipping_update import public_code
from .variants import LIMIT, WHEN, raw, read, stamp

HEAD = re.compile(r"<p>SKU (\S+) [|] KRW ([0-9]{1,9}) [|] Ends (" + WHEN + r")</p>")
SHIP = re.compile(
    r"<p>Delivery ([0-9]{1,9}) [|] Free from ([0-9]{1,9}) after discount or with free delivery coupon</p>"
)
ROW = re.compile(
    r"<p>Code (\S+) [|] For (\S+) [|] Off ([0-9]{1,9}) (KRW|percent) [|] Minimum ([0-9]{1,9}) [|] Free delivery (yes|no)</p>"
)
BLOCK = '<script type="application/json" id="public-coupons">'
CODE = re.compile("[a-z][a-z0-9-]{1,23}")


def require(ok):
    if not ok:
        raise ValueError("Check disclosure, coupon rules and private approval.")


def code(text):
    require(type(text) is str and CODE.fullmatch(text))
    return text


def discount(c, price):
    if c["kind"] == "percent":
        require(c["amount"] < 100 and (price * c["amount"]) % 100 == 0)
        return price * c["amount"] // 100
    return c["amount"]


def validate(doc):
    require(
        type(doc) is dict
        and doc.keys()
        == {
            "public_approved",
            "sku",
            "price",
            "shipping",
            "threshold",
            "until",
            "coupons",
        }
        and doc["public_approved"] is True
    )
    public_code(doc["sku"])
    stamp(doc["until"])
    p = money(doc["price"], 1)
    money(doc["shipping"])
    money(doc["threshold"])
    require(type(doc["coupons"]) is list and 1 <= len(doc["coupons"]) <= 64)
    seen = set()
    for c in doc["coupons"]:
        require(
            type(c) is dict
            and c.keys() == {"code", "sku", "kind", "amount", "free", "minimum"}
        )
        require(code(c["code"]) not in seen)
        seen.add(c["code"])
        public_code(c["sku"])
        require(c["kind"] in ("fixed_cart", "percent") and type(c["free"]) is bool)
        money(c["minimum"])
        money(c["amount"], 1)
        require(0 < discount(c, p) < p)
    return doc


def consent(local):
    require(
        type(local) is dict
        and local.keys()
        == {"synthetic_approved", "sku", "allowed", "ceiling", "expires"}
        and local["synthetic_approved"] is True
    )
    public_code(local["sku"])
    stamp(local["expires"])
    money(local["ceiling"], 1)
    codes = local["allowed"]
    require(
        type(codes) is list
        and 1 <= len(codes) <= 64
        and len({code(x) for x in codes}) == len(codes)
    )
    return local


def render(doc, typed=False):
    validate(doc)
    require(type(typed) is bool)
    lines = [
        f"<p>SKU {doc['sku']} | KRW {doc['price']} | Ends {doc['until']}</p>",
        f"<p>Delivery {doc['shipping']} | Free from {doc['threshold']} after discount or with free delivery coupon</p>",
    ]
    for c in doc["coupons"]:
        unit = "percent" if c["kind"] == "percent" else "KRW"
        flag = "yes" if c["free"] else "no"
        lines.append(
            f"<p>Code {c['code']} | For {c['sku']} | Off {c['amount']} {unit} | Minimum {c['minimum']} | Free delivery {flag}</p>"
        )
    if typed:
        lines.append(
            BLOCK + json.dumps(doc, sort_keys=True, separators=(",", ":")) + "</script>"
        )
    return "\n".join(lines)


def parse(body, typed=False):
    require(type(body) is str and body.isascii() and 0 < len(body) <= LIMIT)
    if typed:
        require(body.count(BLOCK) == 1 and body.endswith("</script>"))
        doc = json.loads(body.split(BLOCK)[1][:-9], object_pairs_hook=unique)
    else:
        lines = body.split("\n")
        require(3 <= len(lines) <= 66)
        head = HEAD.fullmatch(lines[0])
        ship = SHIP.fullmatch(lines[1])
        require(head and ship)
        coupons = []
        for line in lines[2:]:
            row = ROW.fullmatch(line)
            require(row)
            coupons.append(
                {
                    "code": row[1],
                    "sku": row[2],
                    "amount": int(row[3]),
                    "kind": "percent" if row[4] == "percent" else "fixed_cart",
                    "minimum": int(row[5]),
                    "free": row[6] == "yes",
                }
            )
        doc = {
            "public_approved": True,
            "sku": head[1],
            "price": int(head[2]),
            "until": head[3],
            "shipping": int(ship[1]),
            "threshold": int(ship[2]),
            "coupons": coupons,
        }
    require(body == render(doc, typed))
    return doc


def rank(doc, local, at):
    validate(doc)
    consent(local)
    require(doc["sku"] == local["sku"])
    if stamp(at) >= min(stamp(doc["until"]), stamp(local["expires"])):
        return {"status": "expired", "candidates": []}
    rows = []
    for c in doc["coupons"]:
        if (
            c["code"] not in local["allowed"]
            or c["sku"] != doc["sku"]
            or c["minimum"] > doc["price"]
        ):
            continue
        saved = discount(c, doc["price"])
        subtotal = doc["price"] - saved
        delivery = 0 if c["free"] or subtotal >= doc["threshold"] else doc["shipping"]
        total = money(subtotal + delivery, 1)
        if total <= local["ceiling"]:
            rows.append(
                {
                    "code": c["code"],
                    "discount": saved,
                    "shipping": delivery,
                    "estimate": total,
                }
            )
    rows.sort(key=lambda r: r["estimate"])
    return {"status": "check_cart" if rows else "no_hint", "candidates": rows}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    make = sub.add_parser("publish")
    make.add_argument("source", type=Path)
    make.add_argument("--typed", action="store_true")
    pick = sub.add_parser("pick")
    pick.add_argument("local", type=Path)
    pick.add_argument("message", type=Path)
    pick.add_argument("--at", required=True)
    args = cli.parse_args()
    try:
        if args.action == "publish":
            print(render(read(args.source), args.typed))
        else:
            body = raw(args.message).replace("\r\n", "\n").removesuffix("\n")
            print(
                json.dumps(rank(parse(body, BLOCK in body), read(args.local), args.at))
            )
    except (OSError, ValueError, RecursionError):
        cli.error("Check public coupon rows, delivery and approved codes.")


if __name__ == "__main__":
    main()
