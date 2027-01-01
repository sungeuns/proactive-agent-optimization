"""Measure what the existing single-product page already supplies, before and after discovery."""

import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

from . import signpost as sp
from .signpost import prices, require, runtime, unique

OUT = sp.OUT.with_name("signpost-html.json")
PLAN = sp.PLAN.with_name("signpost-html-plan.ko.md")
SCHEMA = "https://schema.org/"
LABELS = {"instock": "InStock", "onbackorder": "BackOrder", "outofstock": "OutOfStock"}


class Product(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ld = self.stock = False
        self.products = []
        self.messages = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "script":
            self.ld = fields.get("type") == "application/ld+json"
        if tag == "p":
            self.stock = "stock" in fields.get("class", "").split()

    def handle_endtag(self, tag):
        if tag == "script":
            self.ld = False
        if tag == "p":
            self.stock = False

    def handle_data(self, data):
        if self.stock and data.strip():
            self.messages.append(data.strip())
        if self.ld:
            parsed = json.loads(data, object_pairs_hook=unique)
            self.products.extend(
                p for p in parsed.get("@graph", [parsed]) if p.get("@type") == "Product"
            )

    def offer(self, url, sku):
        (p,) = self.products
        require(p["url"] == url and p["sku"] == sku)
        (offer,) = p["offers"]
        require(offer["@type"] == "Offer" and offer["url"] == url)
        (price,) = [r for r in offer["priceSpecification"] if "priceType" not in r]
        require(price["priceCurrency"] == "KRW" and price["price"].isdigit())
        key = offer["availability"]
        require(key.startswith(SCHEMA))
        return int(price["price"]), key[len(SCHEMA) :], self.messages


def sizes(data):
    if isinstance(data, str):
        raw = data.encode()
    else:
        raw = (
            json.dumps(data, separators=(",", ":"), ensure_ascii=True)
            .replace("/", r"\/")
            .encode()
        )
    return [len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0))]


def run(pretty):
    products = prices.panel(60)[0][:: -1 if pretty else 1]
    with runtime.store(signpost=True, bytecode=True) as ask:
        ask("batch", seed=products)
        ids = ask("watch", op="ids")
        prices.price(ask, "activate")
        ask("signpost", op="enable", pretty=pretty)
        expected = sp.expected(products, ids)

        def page(i):
            try:
                r = ask("signpost", op="page", index=i)
            except RuntimeError as exc:
                raise RuntimeError(
                    f"Could not render index {i}, pretty={pretty}"
                ) from exc
            html = r["html"]
            info = Product(html).offer(r["url"], f"OW-{i}")
            require(info[:2] == (products[i][0], LABELS[products[i][2]]), str(info))
            return [*info, sizes(html), len(sp.Head(html).hints)]

        with ThreadPoolExecutor(3) as pool:
            before = [page(0), *pool.map(page, range(1, 100))]
            token = prices.publish(ask, [f"OW-{i}" for i in range(100)])
            after = [page(0), *pool.map(page, range(1, 100))]
        require(
            all(
                a[:3] == b[:3] and a[4] == 0 and b[4] == 1
                for a, b in zip(before, after)
            )
        )
        compact = prices.price(ask, "read")
        require(compact["data"]["items"] == expected)
        native = prices.price(ask, "native", ids=ids[:100])
        require(native["status"] == 200)
        actual = []
        for r in native["data"]:
            price = r["prices"]
            require(
                price["currency_code"] == "KRW" and price["currency_minor_unit"] == 0
            )
            actual.append(
                [
                    r["id"],
                    r["sku"],
                    int(price["price"]),
                    int(
                        r["is_in_stock"]
                        and r["is_purchasable"]
                        and not r["is_on_backorder"]
                    ),
                ]
            )
        require(actual == expected)
        for reply in [compact, native]:
            require(
                sizes(reply["data"])[0] == reply["bytes"],
                str([sizes(reply["data"])[0], reply["bytes"]]),
            )
        prices.stop(ask, token)
        require(ask("orders")["count"] == 0)
        return {
            "pretty": pretty,
            "before": before,
            "after": after,
            "compact": sizes(compact["data"]),
            "native": sizes(native["data"]),
            "native_rows": actual,
        }


PIN = "672b6b4e6cdc7f0c0d1c47bc5bf6d506d1280339dd941ba60a6e0c7bbe76750b"


def sources():
    return sp.sources() | {
        str(PLAN.relative_to(sp.ROOT)): sp.digest(PLAN),
        str(sp.OUT.relative_to(sp.ROOT)): sp.digest(sp.OUT),
    }


def check(data):
    require(data["sources"] == sources() and len(data["shops"]) == 2)
    for original, html in zip(sp.load()["shops"], data["shops"]):
        require(
            original["pretty"] is html["pretty"]
            and original["rows"] == html["native_rows"]
        )
        require(len(html["before"]) == len(html["after"]) == 100)
        require(
            html["compact"][0] == original["snapshot_bytes"]
            and 0 < html["compact"][1] < html["native"][1] < html["native"][0]
        )
        for i, (a, b) in enumerate(zip(html["before"], html["after"])):
            unit = original["rows"][i][2]
            if original["rows"][i][3]:
                target = ["InStock", []]
            elif i in original["native"]["availability_difference"]:
                target = ["BackOrder", ["Available on backorder"]]
            else:
                target = ["OutOfStock", ["Out of stock"]]
            require(a[:3] == b[:3] == [unit, *target] and a[4] == 0 and b[4] == 1)
            for raw, gz in (a[3], b[3]):
                require(0 < gz < raw)


def load():
    require(sp.digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def totals(data):
    return {
        name: [
            sum(
                sum(row[3][j] for row in shop[name])
                if name in ("before", "after")
                else shop[name][j]
                for shop in data["shops"]
            )
            for j in range(2)
        ]
        for name in ("before", "after", "native", "compact")
    }


if __name__ == "__main__":
    import sys

    sp.execute(sys.modules[__name__])
