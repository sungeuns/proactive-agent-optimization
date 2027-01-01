"""Validate the four isolated Woo page changes without installing a shop."""

import io
import json
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from optional import markup_shipping_woo as lab


def page(price=97500, sku="LEAD-B"):
    # Preserve a slash escape and unusual whitespace to detect reserialization.
    crumbs = r'{"@type":"BreadcrumbList","name":"x\/y"}'
    offer = {
        "@type": "Offer",
        "availability": "https://schema.org/InStock",
        "priceCurrency": "KRW",
        "price": str(price),
        "shippingDetails": [
            {
                "@type": "OfferShippingDetails",
                "shippingDestination": [
                    {"@type": "DefinedRegion", "addressCountry": "KR"}
                ],
            }
        ],
    }
    product = json.dumps({"@type": "Product", "sku": sku, "offers": [offer]})
    return (
        '<main id="x"><del><span class="woocommerce-Price-amount">111,000</span></del>'
        f'<ins><span class="woocommerce-Price-amount">{price:,}</span></ins>'
        f'<span class="sku">{sku}</span><span class="woocommerce-Price-amount">1,000</span></main>'
        '<script type="application/ld+json">{"@graph" : [\n  '
        + crumbs
        + ",\n "
        + product
        + "]}</script>"
    )


def rendered(cart):
    return {
        "theme": "ipsum",
        "template": "template-canvas.php",
        "summary_calls": 1,
        "sku": cart["sku"],
        "html": page(cart["unit"], cart["sku"]),
    }


class MarkupShippingWoo(unittest.TestCase):
    def test_native_bytes_and_insertions(self):
        html = page()
        unit, shipping, p = lab.paired(html, "LEAD-B", 4000)
        self.assertEqual((unit, shipping), (97500, 4000))
        self.assertEqual(p["B"], html)
        self.assertEqual(p["A"], html[: html.index(",\n {")] + "]}</script>")
        self.assertEqual(
            p["D"],
            p["A"].replace(
                '<main id="x">', '<main id="x"><p data-shipping="KR">배송비 4,000원</p>'
            ),
        )
        extra = (
            ',"shippingRate":{"@type":"MonetaryAmount","value":4000,"currency":"KRW"}'
        )
        self.assertEqual(p["C"].count(extra), 1)
        self.assertEqual(p["C"].replace(extra, ""), html)

    def test_threshold(self):
        for price, expected in ((99999, 2500), (100000, 0), (100001, 0)):
            _, shipping, p = lab.paired(page(price), "LEAD-B", 2500)
            self.assertEqual(shipping, expected)
            self.assertIn(f"배송비 {expected:,}원", p["D"])
            self.assertIn(f'"value":{expected},', p["C"])

    def test_reject_mismatches_and_ambiguous_graph(self):
        html = page()
        for before, after in (
            ("97,500", "97,501"),
            ("LEAD-B", "LEAD-A"),
            ("KRW", "USD"),
            ('"KR"', '"US"'),
            ("InStock", "OutOfStock"),
            ("BreadcrumbList", "Product"),
            ('"price":', '"price":"1","price":'),
            ('"shippingDestination":', '"shippingRate":{},"shippingDestination":'),
            ("</main>", "</main><main></main>"),
            ("</script>", '</script><script type="application/ld+json">{}</script>'),
        ):
            with self.subTest(before=before), self.assertRaises(ValueError):
                lab.paired(html.replace(before, after, 1), "LEAD-B", 4000)

    def test_packing_separate_and_cart_required(self):
        prior = json.loads(lab.woo.REPORT.read_bytes())["phases"]
        cart = prior["fee"]["11"]["cart"]
        snap = {"cost": 2500, "items": {"11": cart.copy()}}
        row = lab.record("fee", "11", rendered(cart), snap, prior)
        self.assertEqual(
            (row["shipping"], row["fee"], row["total"]), (2500, 2200, 102200)
        )
        self.assertIn("배송비 2,500원", row["pages"]["D"])
        self.assertIn('"value":2500,', row["pages"]["C"])
        snap["items"]["11"]["total"] = 100000
        with self.assertRaisesRegex(ValueError, "Cart mismatch"):
            lab.record("fee", "11", rendered(cart), snap, prior)

    def test_ordered_ndjson(self):
        phases = json.loads(lab.woo.REPORT.read_bytes())["phases"]

        @contextmanager
        def fixture():
            items = {}

            def get(cmd):
                if cmd in lab.woo.STEPS:
                    items.update({k: phases[cmd][k]["cart"] for k in lab.SKUS})
                    cost = (
                        2500
                        if cmd in {"shipping", "fee", "shipping_again", "reprice"}
                        else 4000
                    )
                    return {"cost": cost, "items": items}
                return rendered(items[cmd.removeprefix("render:")])

            yield get

        out = io.BytesIO()
        with patch.object(lab.woo, "fixture", fixture):
            lab.stream(out)
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(
            [(r["phase"], r["key"]) for r in rows],
            [(phase, k) for phase in lab.woo.STEPS for k in lab.SKUS],
        )
        self.assertEqual(len(rows), 36)
        for r in rows:
            self.assertEqual(
                set(r),
                {"phase", "key", "sku", "unit", "shipping", "fee", "total", "pages"},
            )
            self.assertEqual(list(r["pages"]), list("ABCD"))
