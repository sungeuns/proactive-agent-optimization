"""Publish a public KRW bulletin or compare complete price rows under a body limit."""

import argparse
import json
import re
import sys
from pathlib import Path

from .basket_choice import money, unique
from .offer_line import SKU
from .sale_times import iso, parse_time
from .shipping_update import public_code

FORMATS = ("html", "inline", "tail", "table", "lead")
# The five pre-specified display arms stay distinct from the follow-up.
OUTPUTS = (*FORMATS, "compact")
MAX = 1000
WHEN = r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
ROW = re.compile(
    r"<p>SKU ("
    + SKU.pattern
    + r") \| KRW ([1-9][0-9]{0,8}) \| Ends ("
    + WHEN
    + r")</p>"
)
TOP = re.compile(r"<p>KRW \| Ends (" + WHEN + r")</p>")
TABLE = re.compile(
    r"<tr><td>(" + SKU.pattern + r")</td><td>([1-9][0-9]{0,8})</td></tr>"
)
PAIR = re.compile(r"(" + SKU.pattern + r") ([1-9][0-9]{0,8})")
OPEN = '<script type="application/ld+json">'


def require(value):
    if not value:
        raise ValueError("Check the public price list, timestamp and format")


def validate(doc):
    require(type(doc) is dict and doc.keys() == {"until", "offers"})
    stamp = doc["until"]
    require(
        type(stamp) is str
        and re.fullmatch(WHEN, stamp)
        and iso(parse_time(stamp)) == stamp
    )
    offers = doc["offers"]
    require(type(offers) is list and 1 <= len(offers) <= MAX)
    seen = set()
    for item in offers:
        require(type(item) is list and len(item) == 2)
        key, price = item
        public_code(key)
        require(key not in seen)
        seen.add(key)
        money(price, 1)
    return doc


def linked(key, price, stamp):
    event = {
        "@context": "https://schema.org",
        "@type": "Offer",
        "sku": key,
        "priceCurrency": "KRW",
        "price": str(price),
        "validThrough": stamp,
    }
    return OPEN + json.dumps(event, separators=(",", ":")) + "</script>"


def render(doc, layout):
    validate(doc)
    require(layout in OUTPUTS)
    stamp = doc["until"]
    offers = doc["offers"]
    rows = []
    if layout in ("table", "lead", "compact"):
        rows.append(f"<p>KRW | Ends {stamp}</p>")
        if layout == "table":
            rows.append("<table>")
            rows.extend(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in offers)
            rows.append("</table>")
        else:
            rows.append("<pre>")
            rows.extend(f"{k} {v}" for k, v in offers)
            rows.append("</pre>")
    if layout not in ("table", "compact"):
        for key, price in offers:
            rows.append(f"<p>SKU {key} | KRW {price} | Ends {stamp}</p>")
            if layout == "inline":
                rows.append(linked(key, price, stamp))
    if layout == "tail":
        rows.extend(linked(k, v, stamp) for k, v in offers)
    return "\r\n".join(rows) + "\r\n"


def prefix(body, limit):
    """For these ASCII templates only. A cut row is never a price."""
    require(type(body) is str and body.isascii() and len(body) <= 1048576)
    require(type(limit) is int and 1 <= limit <= 1048576)
    return body[:limit].split("\r\n")[:-1]


def inspect(body, layout, limit):
    """Return hints only from complete visible lines of this known template."""
    require(layout in OUTPUTS)
    lines = prefix(body, limit)
    if not lines:
        return {}
    found = {}
    stamp = None

    def add(key, amount, end):
        nonlocal stamp
        public_code(key)
        require(stamp is None or stamp == end)
        if stamp is None:
            require(iso(parse_time(end)) == end)
            stamp = end
        price = money(int(amount), 1)
        require(key not in found and len(found) < MAX)
        found[key] = price

    if layout in ("table", "lead", "compact"):
        header = TOP.fullmatch(lines[0])
        require(header)
        table = layout == "table"
        start, finish = ("<table>", "</table>") if table else ("<pre>", "</pre>")
        if len(lines) > 1:
            require(lines[1] == start)
        for i, line in enumerate(lines[2:], 2):
            if line == finish:
                if table or layout == "compact":
                    require(i + 1 == len(lines))
                else:
                    for (key, amount), copy in zip(found.items(), lines[i + 1 :]):
                        require(
                            copy == f"<p>SKU {key} | KRW {amount} | Ends {stamp}</p>"
                        )
                    require(len(lines) - i - 1 <= len(found))
                break
            pair = (TABLE if table else PAIR).fullmatch(line)
            require(pair)
            add(pair[1], pair[2], header[1])
    else:
        ld = 0
        order = []
        for line in lines:
            if line.startswith(OPEN):
                require(layout in ("inline", "tail") and ld < len(order))
                key = order[ld]
                require(line == linked(key, found[key], stamp))
                ld += 1
                continue
            m = ROW.fullmatch(line)
            require(m and (ld == len(order) if layout == "inline" else ld == 0))
            add(m[1], m[2], m[3])
            order.append(m[1])
    return found


def report(doc, limit):
    output = {}
    for name in OUTPUTS:
        body = render(doc, name)
        require(
            list(inspect(body, name, len(body)).items())
            == [tuple(it) for it in doc["offers"]]
        )
        seen = inspect(body, name, limit)
        output[name] = {
            "bytes": len(body),
            "visible": len(seen),
            "missing": len(doc["offers"]) - len(seen),
        }
    return output


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("source", type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--bytes", type=int, default=20000)
    group.add_argument("--publish", choices=OUTPUTS)
    args = cli.parse_args()
    try:
        with args.source.open("rb") as src:
            raw = src.read(1048577)
        require(len(raw) <= 1048576)
        doc = validate(json.loads(raw.decode("ascii"), object_pairs_hook=unique))
        if args.publish:
            sys.stdout.buffer.write(render(doc, args.publish).encode("ascii"))
        else:
            print(json.dumps(report(doc, args.bytes), indent=2))
    except (ValueError, OSError, RecursionError):
        cli.error("Check public offers, UTC closing time and byte limit.")


if __name__ == "__main__":
    main()
