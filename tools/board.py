"""Build a short-lived public price list from one local test shop response, offline."""

import argparse
import html as markup
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from .delivery_check import estimate
from .woo_watch import Invalid, load

NAME = "offerwatch-board.json"
VERSION = "offerwatch-kr-1"


def require(condition):
    if not condition:
        raise Invalid("invalid board")


def build(products, check, now):
    """Reject the entire input on ambiguity. Omit unavailable or very short offers."""
    require(isinstance(products, list) and 1 <= len(products) <= 100)
    rows = []
    seen = set()
    codes = set()
    sites = set()
    read = now
    for p in products:
        require(type(p["id"]) is int and 0 < p["id"] <= 10**12 and p["id"] not in seen)
        seen.add(p["id"])
        link = p["permalink"]
        require(
            isinstance(link, str)
            and link.startswith("https://")
            and "\\" not in link
            and not re.search(r"[\s\x00-\x1f\x7f]", link)
        )
        site = urlsplit(link)
        require(
            not site.fragment and len(site.netloc) <= 253 and site.path.startswith("/")
        )
        require(
            re.fullmatch(
                r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", site.netloc
            )
        )
        sites.add("https://" + site.netloc)
        require(len(sites) == 1)
        status = estimate(p, check, now)
        if status in ("not_offered", "window"):
            continue
        require(status == "ok")
        d = p["extensions"]["offerwatch-delivery"]
        if now - d["read"] > 15:
            continue
        require(d["sku"].lower() not in codes)
        codes.add(d["sku"].lower())
        read = min(read, d["read"])
        rows.append([d["id"], d["sku"], d["unit"], d["shipping"], d["until"]])
    require(rows and all(r[-1] <= read + 86400 for r in rows))
    return {
        "format": VERSION,
        "origin": sites.pop(),
        "read": read,
        "rows": sorted(rows),
    }


def encode(data):
    body = (json.dumps(data, separators=(",", ":")) + "\n").encode()
    require(len(body) <= 16384)
    return body


def visible(value, html=True):
    """One line per item for agents which only retain the visible page text."""
    header = f"한국 비회원 1개, 쿠폰 없음 · 원 · {value['origin']} · 확인 {value['read']}\n번호\tSKU\t상품가\t배송비\t확인기한(Unix초)"
    lines = [header] + ["\t".join(map(str, row)) for row in value["rows"]]
    text = "\n".join(lines)
    if html:
        text = (
            '<!doctype html><html lang="ko"><meta charset="utf-8">'
            "<title>OfferWatch 배송 포함 예상액 확인용 가격표</title>"
            "<pre>" + markup.escape(text) + "</pre></html>"
        )
    return (text + "\n").encode()


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Expected products.json and the original public request marker.\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "products", type=Path, help="test Store API products JSON, 1 to 100 items"
    )
    parser.add_argument("check", help="original public offerwatch_check request marker")
    parser.add_argument("--format", choices=("json", "html", "text"), default="json")
    args = parser.parse_args()
    try:
        items = load(args.products)
        value = build(items, args.check, int(time.time()))
        raw = (
            encode(value)
            if args.format == "json"
            else visible(value, args.format == "html")
        )
    except (ValueError, AttributeError, KeyError, TypeError, IndexError, OverflowError):
        parser.exit(
            1,
            "No usable public list. Check the host, product response, request marker and clock.\n",
        )
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    main()
