"""The seller does not get any private state or delivery authority from this line."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.offer_line import (
    Invalid,
    note,
    parts,
    review_line,
    verify_sources,
    verify_text,
)

WHEN = "2031-06-05T03:04:05+09:00"
LINE = "SKU OW-42 | KRW 100000 | Ends 2031-06-04T18:04:05Z"


class Publication(unittest.TestCase):
    def test_preflight_with_all_shipping_mail_fixtures(self):
        from itertools import product

        from optional import surprise_reader as cases

        decisions = []
        for mode, encoding, i in product(cases.MODES, cases.CTES, range(3)):
            msg = cases.wire((mode, encoding, i))
            plain, html = (
                msg.get_body(preferencelist=(kind,)) for kind in ("plain", "html")
            )
            try:
                verify_sources(
                    plain.get_content() if plain else "",
                    html.get_content() if html else "",
                    *cases.ITEMS[i],
                    review=cases.DATES[i],
                )
                valid = True
            except Invalid:
                valid = False
            self.assertEqual(valid, mode in ("first", "before_long"), mode)
            decisions.append(valid)
        self.assertEqual((len(decisions), sum(decisions)), (84, 12))

    def test_optional_shipping_review(self):
        time = "2031-06-05T03:00:00+09:00"
        stamp = "2031-06-04T18:00:00Z"
        expected = f"SKU OW-42 | Check shipping at {stamp}"
        self.assertEqual(review_line("OW-42", WHEN, time), expected)
        self.assertIn(
            f'<time datetime="{stamp}">{stamp}</time>',
            note("OW-42", 100000, WHEN, review=time),
        )
        args = [
            sys.executable,
            "-B",
            "-m",
            "tools.offer_line",
            "OW-42",
            "100000",
            WHEN,
            "--shipping-review",
            time,
        ]
        pair = subprocess.check_output(args).decode()
        self.assertEqual(pair, LINE + "\n" + expected + "\n")
        verify_text(pair, LINE, review=expected)
        with TemporaryDirectory() as tmp:
            text = Path(tmp) / "public.txt"
            html = Path(tmp) / "public.html"
            raw = subprocess.check_output([*args, "--html"]).decode()
            html.write_text(raw, encoding="utf8")
            text.write_text(pair + "A" * 22000, encoding="utf8")
            cmd = [*args, "--preflight", text, html]
            self.assertIn(b"match", subprocess.check_output(cmd))
            html.write_text(raw.replace("18:00", "18:01"), encoding="utf8")
            result = subprocess.run(cmd, capture_output=True, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(bytes(html), result.stderr)
        for original in (
            pair + "A" * 22000 + "\n" + expected,
            "a\n" + pair,
            pair + "한" * 22000,
        ):
            with self.assertRaises(Invalid):
                verify_sources(original, raw, "OW-42", 100000, WHEN, review=time)
        for broken in (LINE, pair + expected, pair.replace("18:00", "18:01")):
            with self.assertRaises(Invalid):
                verify_text(broken, LINE, review=expected)
        with self.assertRaises(Invalid):
            verify_text(pair, LINE)
        for bad in (
            WHEN,
            "2031-06-04T18:04:05Z",
            "2031-02-29T12:00:00Z",
            "2000-01-01T00:00:00+09:00",
            "<a>",
        ):
            with self.assertRaises(Invalid):
                review_line("OW-42", WHEN, bad)

    def test_explicit_zone_and_exact_public_fields(self):
        result = parts("OW-42", 100000, WHEN)
        self.assertEqual(result["line"], LINE)
        self.assertEqual(result["time_open"], '<time datetime="2031-06-04T18:04:05Z">')
        obj = json.loads(result["script"].split(">", 1)[1].split("<", 1)[0])
        self.assertEqual(set(obj), {"@type", "@context", "sku", "offers"})
        self.assertEqual(
            obj["offers"],
            {
                "@type": "Offer",
                "price": "100000",
                "priceCurrency": "KRW",
                "availability": "https://schema.org/InStock",
                "validThrough": "2031-06-04T18:04:05Z",
            },
        )
        self.assertEqual(result, parts("OW-42", 100000, "2031-06-04T11:04:05-07:00"))

    def test_unrepresentable(self):
        for sku in (
            "",
            "a",
            "<script>",
            "-ABC",
            "1--2",
            "AB\n",
            "A" * 60,
            "www.test",
            "X Z",
            "X|Y",
            "품목",
        ):
            with self.assertRaises(Invalid):
                parts(sku, 100000, WHEN)
        for price in (0, True, -1, 1.5, "100000", 10**12):
            with self.assertRaises(Invalid):
                parts("OW-42", price, WHEN)
        for at in (
            "2031-06-05T03:04:05",
            "2031-02-29T00:00:00Z",
            "2030-01-01T00:00Z",
            "2031-01-01T00:00:00-00:00",
            "2030-01-02T00:00:00+14:01",
        ):
            with self.assertRaises(Invalid):
                parts("OW-42", 100000, at)

    def test_no_mixing(self):
        verify_text("SKU OW-42\n  " + LINE + "\n", LINE)
        for doc in (
            "",
            LINE + "\n" + LINE,
            LINE[:-1],
            "before " + LINE,
            LINE + "\n" + LINE.replace("OW", "JK"),
            "X" * 65537 + "\n" + LINE,
        ):
            with self.assertRaises(Invalid):
                verify_text(doc, LINE)

    def test_cli(self):
        args = [sys.executable, "-B", "-m", "tools.offer_line", "OW-42", "100000", WHEN]
        self.assertEqual(subprocess.check_output(args).decode(), LINE + "\n")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "captured.txt"
            for content, code in ((LINE.encode(), 0), (b"\xfe", 2), (b"unrelated", 2)):
                path.write_bytes(content)
                result = subprocess.run(
                    [*args, "--receipt", path], capture_output=True, check=False
                )
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"unrelated", result.stdout + result.stderr)
                self.assertNotIn(bytes(path), result.stdout + result.stderr)
