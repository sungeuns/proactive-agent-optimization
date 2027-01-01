import json
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import sale_card as card

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/return"
ORIGINAL = (EXAMPLES / "offer.html").read_text()
SENTENCE = (EXAMPLES / "sentence.txt").read_text()
FACTS = {
    "sku": "LAMP-1",
    "identifier": "event-4",
    "price": "95000",
    "priceCurrency": "KRW",
    "validFrom": "2027-01-18T00:00:00Z",
    "validThrough": "2027-01-19T00:00:00Z",
}


class Publication(unittest.TestCase):
    def test_every_style_and_sentence(self):
        self.assertEqual(card.render(FACTS) + "\n", ORIGINAL)
        self.assertEqual(card.from_text(SENTENCE), FACTS)
        for style, locale in product(card.STYLES, card.LAYOUTS):
            with self.subTest(style=style, locale=locale):
                source = card.render(FACTS, style, locale)
                self.assertEqual(card.inspect_card(source), FACTS)
                self.assertEqual(
                    card.compare(source, SENTENCE),
                    {"match": True, "markup": "unknown", "changed": []},
                )
                if style != "jsonld":
                    for value in FACTS.values():
                        self.assertEqual(source.count(value), 1)

    def test_zero_copy_price_change(self):
        new = ORIGINAL.replace("95000", "98000")
        self.assertEqual(
            card.compare(ORIGINAL, new),
            {"match": False, "changed": ["price"], "markup": "html"},
        )
        for mode in ("fixed", "all", "micro", "labels", "auto"):
            self.assertEqual(card.inspect_card(new, mode)["price"], "98000")

    def test_partial_metadata_or_conflict(self):
        block = card.render(FACTS, "jsonld")
        for broken in (
            ORIGINAL + ORIGINAL,
            ORIGINAL.replace('itemprop="sku"', ""),
            ORIGINAL.replace('data-ow-field="price"', 'data-ow-field="sku"'),
            ORIGINAL.replace('data-ow-card="1"', 'data-ow-card="2"'),
            ORIGINAL.replace("data-ow-card", "hidden data-ow-card"),
            ORIGINAL.replace('itemprop="price"', 'style="display:none"'),
            ORIGINAL.replace("</time>", '</time><img src="private">'),
            ORIGINAL.replace("<time", '<time datetime="2026-01-01"'),
            block.replace('"95000"', '"99999"'),
            block.replace('"sku":', '"sku":"OLD","sku":'),
            block.replace('"Offer"', '"Product"'),
            block.replace("LAMP-1", "temp", 1)
            .replace("event-4", "LAMP-1", 1)
            .replace("temp", "event-4", 1),
            ORIGINAL.replace(">95000<", ">９５０００<"),
            ORIGINAL.replace("2027-01-19", "2027-01-17"),
            "<!--foo-->" + ORIGINAL,
            ORIGINAL + "<script>alert(1)</script>",
            " " * 8193 + ORIGINAL,
        ):
            with self.subTest(value=broken[:70]), self.assertRaises(ValueError):
                card.inspect_card(broken)

    def test_closed_text_grammar(self):
        for text in (
            "",
            SENTENCE * 2,
            "Please buy " + SENTENCE,
            SENTENCE.replace("마감", "시작"),
            SENTENCE.replace("KRW", "USD"),
            SENTENCE.replace("95000", "0"),
            SENTENCE.replace("2027-01-18", "2027-02-30"),
            SENTENCE.replace("event-4", "event-4>"),
            SENTENCE + " please send",
            SENTENCE.replace(" · ", " | "),
        ):
            with self.assertRaises(ValueError):
                card.from_text(text)

    def test_invalid_or_injected_values(self):
        for key, bad in (
            ("sku", "상품"),
            ("sku", "a" * 49),
            ("sku", "<>"),
            ("identifier", "<script>"),
            ("price", True),
            ("price", "09"),
            ("validFrom", "2027-01-18Z"),
        ):
            with self.assertRaises(ValueError):
                card.render(FACTS | {key: bad})

    def test_cli_utc_identity_and_exit_codes(self):
        def run(*args):
            return subprocess.run(
                [sys.executable, "-B", "-m", "tools.sale_card", *args],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        params = ("95000", "2027-01-18T09:00:00+09:00", "2027-01-19T09:00:00+09:00")
        self.assertEqual(run("create", "LAMP-1", "event-4", *params).stdout, ORIGINAL)
        for bad in ("EVENT-4", "private value", "a" * 41):
            r = run("create", "LAMP-1", bad, *params)
            self.assertEqual(r.returncode, 1)
            self.assertNotIn(bad, r.stderr)
        original = EXAMPLES / "offer.html"
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "notice"
            target.write_text(SENTENCE.replace("95000", "88000"))
            result = run("compare", original, target)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)["changed"], ["price"])
            target.write_bytes(b"tokentest" + b" " * 8200)
            result = run("compare", original, target)
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("tokentest", result.stderr)
            self.assertFalse(result.stdout)
