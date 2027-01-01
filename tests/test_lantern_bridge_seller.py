"""Offline, one approved CSV group. No upstream libraries needed."""

import hashlib
import json
import re
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_bridge_seller as app

SCRIPT = Path(app.__file__).resolve()
SAMPLE_HASH = "b1ecaea68fc7d9f9d57dceaa0dfeb7e8dfe831de22a486f7d98b5cc69510a1a1"


class Cards(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.items = []
        self.active = False
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "section":
            self.active = True
            self.items.append([])

    def handle_endtag(self, tag):
        if tag == "section":
            self.active = False

    def handle_data(self, text):
        if self.active and text not in {" · ", "원 · "}:
            self.items[-1].append(text)


def table(*lines):
    return (app.HEADER + "\n" + "\n".join(lines)).encode()


class BridgeSeller(unittest.TestCase):
    def test_live_fixture_fingerprint(self):
        with TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-B", "-I", SCRIPT],
                cwd=tmp,
                capture_output=True,
                check=True,
            )
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertFalse(result.stderr)
        self.assertEqual(hashlib.sha256(result.stdout).hexdigest(), SAMPLE_HASH)
        self.assertEqual(result.stdout, app.render(app.SAMPLE.read_bytes()).encode())

    def test_visible_and_structured_values(self):
        for blob in (
            app.SAMPLE.read_bytes(),
            table("L1,대형 & XL,1,InStock", "S_2,85/90,99999999,PreOrder"),
        ):
            body = app.render(blob)
            self.assertEqual(
                body, app.render(b"\xef\xbb\xbf" + blob.replace(b"\n", b"\r\n"))
            )
            self.assertNotIn("src=", body)
            [data] = re.findall(
                '<script type="application/ld\\+json">(.*?)</script>', body
            )
            group = json.loads(data)
            self.assertEqual(group["@type"], "ProductGroup")
            self.assertEqual(group["variesBy"], "https://schema.org/size")
            rows = app.parse(blob)
            for (sku, size, price, status), card, p in zip(
                rows, Cards(body).items, group["hasVariant"], strict=True
            ):
                self.assertEqual(card, [sku, size, str(price), app.LABELS[status]])
                self.assertEqual((p["sku"], p["size"]), (sku, size))
                self.assertEqual(
                    p["offers"],
                    {
                        "@type": "Offer",
                        "price": price,
                        "priceCurrency": "KRW",
                        "availability": "https://schema.org/" + status,
                    },
                )

    def test_strict_public_fields(self):
        a = "A,Large,1,InStock"
        bad = [
            table(),
            table(a, a),
            table(a, "a,Small,2,OutOfStock"),
            table(a + ",extra"),
            table("A,Large,1,Unknown"),
            table("A,Large,1,"),
            table("A,Large,1,instock"),
            table("A,Large,1, InStock"),
            table("A, ,1,InStock"),
            table("A,Large,1,InStock\r"),
            table("A,</script>,1,InStock"),
            table("javascript:x,Large,1,InStock"),
            table("=SUM(),Large,1,InStock"),
            table("A@example.com,Large,1,InStock"),
            table(a).replace(b"availability", b"note"),
            table(a).replace(b"sku", b"sku,account"),
            table(a) + b"\n\n",
            b"\xff",
            b"x" * (app.MAX_BYTES + 1),
            table(*(f"S{i},M,1,InStock" for i in range(101))),
        ]
        for amount in (
            "",
            "0",
            "+1",
            "01",
            "1.1",
            "1,000",
            "100000000",
            "-5",
            "1e4",
            "９",
        ):
            bad.append(table(f"A,Large,{amount},InStock"))
        for raw in bad:
            with self.subTest(raw=raw[:64]), self.assertRaises(ValueError):
                app.render(raw)

    def test_script_escape(self):
        raw = {"size": "</ScRiPt><script>1 & 2</script>\u2028"}
        safe = app.script_data(raw)
        self.assertFalse({"<", ">", "&", "\u2028"}.intersection(safe))
        self.assertEqual(json.loads(safe), raw)
        self.assertIn("S &amp; M", app.render(table("A,S & M,1,InStock")))

    def test_failure_is_atomic_and_does_not_echo_input(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "offers.csv"
            p.write_bytes(table("A,L,1,InStock", "B,M,2,private_field"))
            result = subprocess.run(
                [sys.executable, "-B", "-I", SCRIPT, p],
                cwd=tmp,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            self.assertNotIn(b"private_field", result.stderr)
            p.write_bytes(table("A,L,1,InStock"))
            result = subprocess.run(
                [sys.executable, "-B", "-I", SCRIPT, p],
                cwd=tmp,
                capture_output=True,
                check=True,
            )
            self.assertEqual(result.stdout, app.render(p.read_bytes()).encode())
