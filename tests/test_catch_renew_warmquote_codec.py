"""Offline quote codec and cost examples captured from the WarmQuote browser model."""

import json
import re
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path

from tools import offerwatch_renew_warmquote as w

ROOT = Path(__file__).resolve().parents[1]
HEADER = b"period,requests,groups,private\n"
FRAME = {
    "series": "List-1",
    "terms": "guest-KRW-no-coupon-no-tax-no-shipping-v1",
    "rev": 12,
    "at": 1735689600000,
    "until": 1735689660000,
    "quote": {
        "day": "2025-01-01",
        "shop": "Shop_1",
        "skus": ["OW.Q", "OW-S"],
        "price_minor": [96000, 97000],
        "lines": [["OW.Q", 2, 172800], ["OW-S", 1, 97000]],
        "basket_minor": 269800,
    },
}
CARD = (
    b"<article><h1>Shop_1</h1><p>List-1 / guest-KRW-no-coupon-no-tax-no-shipping-v1</p>"
    b"<p>2025-01-01 / revision 12</p><p>From 1735689600000 until 1735689660000</p>"
    b"<table><tr><th>SKU</th><th>Count</th><th>Unit</th><th>Amount</th></tr>"
    b"<tr><td>OW.Q</td><td>2</td><td>96000</td><td>172800</td></tr>"
    b"<tr><td>OW-S</td><td>1</td><td>97000</td><td>97000</td></tr>"
    b"</table><p>Total 269800 KRW</p></article>"
)


def cli(raw, *args):
    return subprocess.run(
        [sys.executable, "-B", "-S", "-m", "tools.offerwatch_renew_warmquote", *args],
        cwd=ROOT,
        input=raw,
        capture_output=True,
        timeout=10,
        check=False,
    )


class QuoteCodec(unittest.TestCase):
    def test_exact_discounted_card_and_batch_cli(self):
        raw = json.dumps(FRAME).encode()
        self.assertEqual(w.markup(FRAME), CARD)
        self.assertEqual(w.extract(raw, "json"), FRAME)
        self.assertEqual(w.extract(CARD, "html"), FRAME)
        rendered = cli(raw + b"\n" + raw, "render")
        self.assertEqual((rendered.returncode, rendered.stderr), (0, b""))
        self.assertEqual(rendered.stdout, (CARD + b"\n") * 2)
        parsed = cli(CARD + b"\r\n" + CARD, "read")
        self.assertEqual((parsed.returncode, parsed.stderr), (0, b""))
        self.assertEqual(
            [json.loads(s) for s in parsed.stdout.splitlines()], [FRAME] * 2
        )

    def test_bounds(self):
        frame = deepcopy(FRAME)
        frame.update(rev=2**53 - 1, series="0" + "_-." * 21, until=frame["at"] + 1)
        frame["quote"].update(
            price_minor=[10**9, 10**9],
            lines=[["OW.Q", 2, 2 * 10**9], ["OW-S", 1, 10**9]],
            basket_minor=3 * 10**9,
        )
        self.assertEqual(w.extract(w.markup(frame), "html"), frame)

    def test_reject_noncanonical_or_misleading_card(self):
        for before, after in [
            (b"<article>", b'<article id="x">'),
            (b"<table>", b"<table><tr hidden><td>0</td></tr>"),
            (b"Shop_1", b"Shop_1</h1><script>alert(1)</script><h1>shop"),
            (b"Shop_1", b"Shop&#95;1"),
            (b"Shop_1", b"_shop"),
            (b"List-1", b"x" * 65),
            (b"List-1", b"List-1\x00"),
            (b"OW-S", b"OW.Q"),
            (b"OW.Q", b"OW/Q"),
            (b"guest-", b"member-"),
            (b"2025-01-01", b"2024-12-31"),
            (b"revision 12", b"revision 012"),
            (b"revision 12", b"revision 9007199254740992"),
            (b"1735689660000", b"1735689660001"),
            (b"1735689660000", b"1735689600000"),
            (b"<td>2", b"<td>1"),
            (b"96000</td>", b"172800</td>"),
            (b"172800", b"172799"),
            (b"97000", b"97001"),
            (b"269800", b"269801"),
            (b"KRW", b"USD"),
            (b"</article>", b""),
        ]:
            with (
                self.subTest(before=before, after=after),
                self.assertRaises(ValueError),
            ):
                w.extract(CARD.replace(before, after, 1), "html")
        for body in (
            CARD * 2,
            CARD + b"\n",
            b"\xff" + CARD,
            b"",
            b"x" * 65537,
            CARD.decode(),
        ):
            with self.assertRaises(ValueError):
                w.extract(body, "html")

    def test_reject_injected_fields_and_format_confusion(self):
        raw = json.dumps(FRAME).encode()
        for body in (
            b'{"rev":12,' + raw[1:],
            b'{"account":"secret",' + raw[1:],
            raw.replace(b'"OW.Q"', b'"OW.Q<"'),
            raw.replace(b'"rev": 12', b'"rev": true'),
            raw.replace(b"269800", b"269800.0"),
            raw + b" " * 65536,
            CARD,
        ):
            with self.assertRaises(ValueError):
                w.extract(body, "json")
        for kind in ("HTML", "text", "json", None):
            with self.assertRaises(ValueError):
                w.extract(CARD, kind)
        for bad in ({"series": "x\n"}, {"rev": True}, {"user": "secret"}):
            with self.assertRaises(ValueError):
                w.markup({**FRAME, **bad})
        reversed_lines = deepcopy(FRAME)
        reversed_lines["quote"]["lines"].reverse()
        with self.assertRaises(ValueError):
            w.markup(reversed_lines)


class Cost(unittest.TestCase):
    def test_browser_examples(self):
        # Captured via compare(rows, 37, 19). No JS runtime needed for this suite.
        html = (ROOT / "docs/renew-warmquote.ko.html").read_text("utf-8")
        sample = re.search(r'const SAMPLE = HEADER \+ (".*?");', html).group(1)
        raw = HEADER.rstrip() + json.loads(sample).encode()
        self.assertEqual(w.parse(raw), [(1, 128, 16, 0), (2, 64, 8, 4), (3, 10, 0, 10)])
        want = {
            "periods": 3,
            "requests": 202,
            "groups": 24,
            "private": 14,
            "cache": 37,
            "overhead": 19,
            "individual": {"carts": 202, "us": 3833960},
            "current": {"carts": 142, "us": 2695160},
            "best": {"carts": 38, "us": 721240},
            "shared": {"carts": 38, "us": 1177240},
            "verified": {"carts": 62, "us": 1632760},
        }
        self.assertEqual(w.compare(raw, 37, 19), want)
        answer = cli(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"), "cost", "37", "19")
        self.assertEqual((answer.returncode, answer.stderr), (0, b""))
        self.assertEqual(json.loads(answer.stdout), want)
        demand = json.loads(
            re.search(
                r'<script id="demand" type="application/json">(.*?)</script>',
                html,
                re.DOTALL,
            ).group(1)
        )
        for kind, carts, costs in [
            (
                "weekly",
                [8250, 8249, 8233, 8233, 16466],
                [156585000, 156566020, 156262340, 312689340, 468951680],
            ),
            (
                "weekly_item",
                [177009, 148351, 99522, 99522, 199044],
                [3359630820, 2815701980, 1888927560, 3779845560, 5668773120],
            ),
        ]:
            rows = [
                ",".join(str(r[k]) for k in ("period", "requests", "groups", "private"))
                for r in demand[kind]
            ]
            report = w.compare(HEADER + "\n".join(rows).encode(), 37, 19)
            self.assertEqual(report["periods"], 22)
            methods = ("individual", "current", "best", "shared", "verified")
            self.assertEqual([report[k]["carts"] for k in methods], carts)
            self.assertEqual([report[k]["us"] for k in methods], costs)

    def test_per_period_rounding_and_private_cost(self):
        report = w.compare(HEADER + b"1,2,1,0\n7,2,1,0\n1000000,7,0,7", 50, 1000)
        self.assertEqual(report["current"]["carts"], 11)
        self.assertEqual(report["shared"], {"carts": 9, "us": 9 * 18980 + 2000000})
        self.assertEqual(report["verified"], {"carts": 11, "us": 11 * 18980 + 2000000})
        maximum = HEADER + b"".join(
            f"{i},1000000,1000000,0\n".encode() for i in range(1, 4097)
        )
        self.assertEqual(
            w.compare(maximum, 100, 1000)["verified"]["us"], 4096 * 1000000 * 1037960
        )
        with self.assertRaises(ValueError):
            w.parse(maximum + b"4097,1,0,1")

    def test_strict_aggregate_inputs(self):
        for text in (
            "",
            "0,1,1,0",
            "1,0,0,0",
            "1,1,1,1",
            "1,1,0,0",
            "1,2,2,1",
            "1,1,0,2",
            "1,1000001,1,0",
            "1000001,1,1,0",
            "1,1,1,0\n1,1,1,0",
            "2,1,1,0\n1,1,1,0",
            "1,1,1,0\n\n",
            "1,1,1,0\r",
            "1,1,1,0,secret",
            "1,1,1",
            "1,1,,0",
            '1,1,"1",0',
            "1,1,01,0",
            "1,1,+1,0",
            "1,1,1.0,0",
            "1,1,1e0,0",
            "1,1, 1,0",
            "1,1,１,0",
            "1,1,=SUM(A1),0",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                w.parse(HEADER + text.encode())
        for raw in (
            None,
            b"\xff",
            b"\xef\xbb\xbf" * 2 + HEADER + b"1,1,1,0",
            HEADER + b"x" * 1048576,
        ):
            with self.assertRaises(ValueError):
                w.parse(raw)
        for cache, overhead in (
            (True, 0),
            (1.0, 0),
            (-1, 0),
            (101, 0),
            (0, False),
            (0, 1001),
            (0, -1),
        ):
            with self.assertRaises(ValueError):
                w.compare(HEADER + b"1,1,1,0", cache, overhead)

    def test_cli_holds_without_disclosing_bad_input(self):
        csv = HEADER + b"1,1,1,0"
        for args, raw in [
            (["cost", "01", "0"], csv),
            (["cost", "0", "1001"], csv),
            (["cost", "100", "0"], csv + b",secret"),
            (["cost", "0"], csv),
            (["read"], CARD + b"secret"),
            (["render"], b'{"id":"secret"}'),
        ]:
            p = cli(raw, *args)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual((p.stdout, p.stderr), (b"", b"hold\n"))
