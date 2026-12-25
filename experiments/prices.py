"""Controlled HTML price extraction. Python 3.10+, no network or external packages."""

import csv
import json
import re
from html.parser import HTMLParser
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
LAYOUTS = {
    "plain": "<h1>Queen mattress</h1> {now}",
    "list": "<del>₩1,000,000</del> {now}",
    "financing": "<p>Installments from ₩58,334</p> {now}",
    "delivery": "<small>Shipping ₩0</small> {now}",
    "sibling": "<aside>Single ₩590,000</aside> <h1>Queen</h1> {now}",
    "coupon": "{now} <footer>Voucher ₩10,000</footer>",
}
# Same product, one price before and one during a 30% sale. Prices include delivery.
STATES = [("before", 1000000, 700000), ("during", 700000, 1000000)]
LIMIT = 700000


def render(layout, price, structured=None):
    visible = layout.format(now=f'<span class="current">₩{price:,}</span>')
    if structured is None:
        return visible
    schema = {
        "@context": "https://schema.org",
        "@type": "Product",
        "sku": "Q",
        "name": "Queen mattress",
        "offers": {
            "@type": "Offer",
            "priceCurrency": "KRW",
            "price": str(structured),
            "availability": "https://schema.org/InStock",
        },
    }
    return (
        visible
        + '<script type="application/ld+json">'
        + json.dumps(schema)
        + "</script>"
    )


class Reader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.visible, self.prices, self.schema = [], [], []
        self.active = self.script = False

    def handle_starttag(self, tag, attrs):
        self.active = tag == "span" and dict(attrs).get("class") == "current"
        self.script = (
            tag == "script" and dict(attrs).get("type") == "application/ld+json"
        )

    def handle_endtag(self, tag):
        self.active = self.script = False

    def handle_data(self, text):
        if self.script:
            self.schema.append(json.loads(text))
            return
        for value in re.findall(r"₩([0-9,]+)", text):
            amount = int(value.replace(",", ""))
            self.visible.append(amount)
            if self.active:
                self.prices.append(amount)

    def read(self, method):
        if method == "first":
            return self.visible[0]
        if method == "selector":
            return self.prices[0]
        for product in self.schema:
            if (
                product.get("sku") == "Q"
                and product["offers"]["priceCurrency"] == "KRW"
            ):
                return int(product["offers"]["price"])
        return None


def run():
    rows = []
    for name, layout in LAYOUTS.items():
        for state, truth, wrong in STATES:
            for arm, method, markup in [
                ("A-first", "first", None),
                ("A-selector", "selector", None),
                ("B-current", "schema", truth),
                ("B-conflict", "schema", wrong),
            ]:
                reader = Reader()
                reader.feed(render(layout, truth, markup))
                observed = reader.read(method)
                hit = observed is not None and 0 < observed <= LIMIT
                expected = truth <= LIMIT
                rows.append(
                    {
                        "arm": arm,
                        "layout": name,
                        "state": state,
                        "truth": truth,
                        "extracted": observed,
                        "exact": int(observed == truth),
                        "fp": int(hit and not expected),
                        "fn": int(expected and not hit),
                    }
                )
    return rows


if __name__ == "__main__":
    rows = run()
    with (BASE / "results/prices.csv").open("w", encoding="utf8", newline="") as file:
        out = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)
    for arm in sorted({r["arm"] for r in rows}):
        group = [r for r in rows if r["arm"] == arm]
        print(
            arm,
            len(group),
            {k: sum(r[k] for r in group) for k in ("exact", "fp", "fn")},
        )
