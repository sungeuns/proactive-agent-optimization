"""Publish fixed sample variant rows or privately select one quote to check."""

import argparse
import json
import re
from pathlib import Path

from .basket_choice import estimate, money, unique
from .digest import WHEN
from .sale_times import iso, parse_time
from .shipping_update import public_code

LIMIT = 1024 * 1024
HEAD = re.compile(
    r"<p>Group (\S+) \| Revision ([1-9][0-9]{0,8}) \| Ends (" + WHEN + r")</p>"
)
ROW = re.compile(
    r"<p>SKU (\S+) \| Size (\S+) \| KRW ([1-9][0-9]{0,8}) \| (In stock|Sold out)</p>"
)
SHIPPING = re.compile(
    r"<p>KR delivery ([0-9]{1,9}) \| Free from ([0-9]{1,9}) (before|after) coupon</p>"
)


def require(test):
    if not test:
        raise ValueError("Check this public group and local approvals")


def stamp(value):
    require(
        type(value) is str
        and re.fullmatch(WHEN, value)
        and iso(parse_time(value)) == value
    )
    return int(parse_time(value).timestamp())


def request(data):
    require(
        type(data) is dict
        and data.keys()
        == {
            "synthetic_approved",
            "group",
            "allowed",
            "sizes",
            "ceiling",
            "coupon",
            "preference",
            "expires",
        }
    )
    require(data["synthetic_approved"] is True)
    public_code(data["group"])
    stamp(data["expires"])
    money(data["ceiling"], 1)
    money(data["coupon"], 1)
    require(data["preference"] in ("total", "priority"))
    keys = data["allowed"]
    sizes = data["sizes"]
    require(type(keys) is list and 1 <= len(keys) <= 128 and type(sizes) is dict)
    for sku in keys:
        public_code(sku)
        public_code(sizes.get(sku))
    require(len(set(keys)) == len(keys) and sizes.keys() == set(keys))
    return data


def validate(doc):
    require(
        type(doc) is dict
        and doc.keys() == {"group", "revision", "until", "terms", "items"}
    )
    public_code(doc["group"])
    money(doc["revision"], 1)
    stamp(doc["until"])
    t = doc["terms"]
    if t is not None:
        require(
            type(t) is dict
            and t.keys() == {"fee", "minimum", "before_coupon"}
            and type(t["before_coupon"]) is bool
        )
        money(t["fee"])
        money(t["minimum"])
    require(type(doc["items"]) is list and 1 <= len(doc["items"]) <= 128)
    seen = set()
    sizes = set()
    for v in doc["items"]:
        require(type(v) is dict and v.keys() == {"sku", "size", "price", "stock"})
        public_code(v["sku"])
        public_code(v["size"])
        require(
            v["sku"] not in seen and v["size"] not in sizes and type(v["stock"]) is bool
        )
        seen.add(v["sku"])
        sizes.add(v["size"])
        money(v["price"], 1)
    return doc


def structured(doc):
    rows = [
        {
            "@type": "Product",
            "sku": v["sku"],
            "size": v["size"],
            "offers": {
                "@type": "Offer",
                "priceCurrency": "KRW",
                "price": str(v["price"]),
                "validThrough": doc["until"],
                "availability": "https://schema.org/"
                + ("InStock" if v["stock"] else "OutOfStock"),
            },
        }
        for v in doc["items"]
    ]
    group = {
        "@context": "https://schema.org",
        "@type": "ProductGroup",
        "productGroupID": doc["group"],
        "variesBy": ["https://schema.org/size"],
        "hasVariant": rows,
    }
    return (
        '<script type="application/ld+json">'
        + json.dumps(group, separators=(",", ":"))
        + "</script>"
    )


def render(doc, linked=False):
    validate(doc)
    require(type(linked) is bool)
    parts = [
        f"<p>Group {doc['group']} | Revision {doc['revision']} | Ends {doc['until']}</p>"
    ]
    for v in doc["items"]:
        flag = "In stock" if v["stock"] else "Sold out"
        parts.append(
            f"<p>SKU {v['sku']} | Size {v['size']} | KRW {v['price']} | {flag}</p>"
        )
    t = doc["terms"]
    if t is not None:
        basis = "before" if t["before_coupon"] else "after"
        parts.append(
            f"<p>KR delivery {t['fee']} | Free from {t['minimum']} {basis} coupon</p>"
        )
    if linked:
        parts.append(structured(doc))
    return "\n".join(parts)


def parse(body):
    require(type(body) is str and body.isascii() and 0 < len(body) <= LIMIT)
    lines = body.split("\n")
    require(2 <= len(lines) <= 131)
    h = HEAD.fullmatch(lines.pop(0))
    require(h)
    linked = lines[-1].startswith("<script")
    if linked:
        lines.pop()
    t = None
    if lines and (rule := SHIPPING.fullmatch(lines[-1])):
        lines.pop()
        t = {
            "fee": int(rule[1]),
            "minimum": int(rule[2]),
            "before_coupon": rule[3] == "before",
        }
    items = []
    for line in lines:
        m = ROW.fullmatch(line)
        require(m)
        items.append(
            {"sku": m[1], "size": m[2], "price": int(m[3]), "stock": m[4] == "In stock"}
        )
    doc = {
        "group": h[1],
        "revision": int(h[2]),
        "until": h[3],
        "items": items,
        "terms": t,
    }
    # Equality checks all visible and structured fields, including SKU/price pairing.
    require(body == render(doc, linked))
    return doc


def candidates(local, doc):
    request(local)
    validate(doc)
    require(local["group"] == doc["group"])
    info = {v["sku"]: v for v in doc["items"]}
    candidates = []
    for rank, sku in enumerate(local["allowed"]):
        if sku not in info:
            continue
        v = info[sku]
        require(v["size"] == local["sizes"][sku])
        if not v["stock"]:
            continue
        p = v["price"]
        d = local["coupon"]
        require(d < p)
        charge = p - d if doc["terms"] is None else estimate(p, d, doc["terms"])["use"]
        if charge <= local["ceiling"]:
            candidates.append((rank, sku, charge))
    if local["preference"] == "total":
        candidates.sort(key=lambda r: (r[2], r[0]))
    return [key for _, key, _ in candidates]


def select(local, doc, at):
    now = stamp(at)
    keys = candidates(local, doc)
    if now >= min(stamp(local["expires"]), stamp(doc["until"])):
        return {"status": "expired"}
    if not keys:
        return {"status": "no_hint"}
    return {
        "status": "check_cart",
        "sku": keys[0],
        "shipping_known": doc["terms"] is not None,
    }


def raw(path):
    with path.open("rb") as stream:
        buf = stream.read(LIMIT + 1)
    require(len(buf) <= LIMIT)
    return buf.decode("ascii")


def read(path):
    return json.loads(raw(path), object_pairs_hook=unique)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = cli.add_subparsers(dest="action", required=True)
    make = sub.add_parser("publish")
    make.add_argument("source", type=Path)
    make.add_argument("--linked", action="store_true")
    agent = sub.add_parser("pick")
    agent.add_argument("local", type=Path)
    agent.add_argument("message", type=Path)
    agent.add_argument("--at", required=True)
    args = cli.parse_args()
    try:
        if args.action == "publish":
            print(render(read(args.source), args.linked))
        else:
            doc = parse(raw(args.message).replace("\r\n", "\n").removesuffix("\n"))
            print(json.dumps(select(read(args.local), doc, args.at)))
    except (ValueError, RecursionError, OSError):
        cli.error(
            "Cannot check this request. Review the original public snapshot and exact approved options."
        )


if __name__ == "__main__":
    main()
