"""Read one controlled public page. All private checks stay on this machine."""

import itertools
import json
import subprocess
import sys
import unittest
from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path

from tools import offerwatch_renew_page as page

ROOT = Path(__file__).resolve().parents[1]
CSV = (ROOT / "examples/renew-calendar/shift.csv").read_bytes()
SAMPLE = [
    1768089600000,
    1768089600100,
    [
        ["BAG", 120000, 95000],
        ["BOX", 120000, 95000],
        ["CUP", 110000, 95000],
        ["PEN", 120000, 95000],
    ],
]


def options():
    return {
        "store": "shop",
        "sample": deepcopy(SAMPLE),
        "watches": {s: [1767225600100, 100000] for s, _, _ in SAMPLE[2]},
        "now": SAMPLE[1],
        "until": SAMPLE[1] + 10000,
        "consent": True,
        "limit": 4,
    }


def cli(raw, *args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "tools.offerwatch_renew_page", *args],
        cwd=ROOT,
        input=raw,
        capture_output=True,
        timeout=10,
        check=False,
    )


class Inspect(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.visible = []
        self.hidden = False
        self.script = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag in ("script", "style"):
            self.hidden = tag

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = False

    def handle_data(self, data):
        if self.hidden == "script":
            self.script.append(data)
        elif not self.hidden:
            self.visible.append(data)


class PageTest(unittest.TestCase):
    def setUp(self):
        self.html = page.publish(CSV, store="shop")

    def test_visible_and_machine_prices_include_nonqualifying_record(self):
        inspector = Inspect()
        inspector.feed(self.html.decode())
        inspector.close()
        self.assertEqual(
            [a for t, a in inspector.tags if t == "script"],
            [{"type": "application/ld+json"}],
        )
        self.assertFalse(
            any({"src", "href", "action"} & set(a) for _, a in inspector.tags)
        )
        doc = json.loads("".join(inspector.script))
        self.assertIsInstance(doc["@context"], dict)
        self.assertEqual(
            [doc[k] for k in ("ow:store", "ow:fromMs", "ow:toMs")],
            ["shop", *SAMPLE[:2]],
        )
        offers = {item["sku"]: item["offers"] for item in doc["itemListElement"]}
        self.assertEqual(offers["CUP"]["ow:lastRegular"]["ow:unitKRW"], 90000)
        self.assertEqual(offers["CUP"]["priceCurrency"], "KRW")
        text = "".join(inspector.visible)
        self.assertIn("90,000원", text)
        self.assertIn("5,000원 높습니다.", text)
        self.assertIn("2026-01-11T00:00:00.100Z", text)
        self.assertEqual(text.count("95,000원"), 4)
        self.assertEqual(text.count("25,000원 낮습니다."), 3)
        for secret in (b"watches", b"consent", b"1767225600100", b"100000"):
            self.assertNotIn(secret, self.html)

    def test_exact_inverse_all_price_patterns(self):
        for units in itertools.product((4, 6, 8), repeat=4):
            lines = [page.cal.HEADER]
            for i, unit in enumerate(units, 1):
                lines.append(f"SKU,{i},{i},{unit if unit == 6 else 9},{unit}")
            raw = "\n".join(lines).encode()
            html = page.publish(raw, store="shop")
            self.assertEqual(
                page.extract(html, store="shop"), json.loads(page.cal.pack(raw))
            )
            self.assertEqual(
                page.read_page(html, store="shop"),
                page.digest.publish(raw, store="shop"),
            )

    def test_single_sku(self):
        single = page.publish(CSV, store="shop", sku="PEN")
        self.assertNotIn(b"BAG", single)
        opts = options()
        opts["sample"][2] = [SAMPLE[2][-1]]
        opts["watches"] = {"PEN": [1767225600100, 100000]}
        self.assertEqual(page.review(single, **opts)["check"], ["PEN"])
        with self.assertRaises(ValueError):
            page.review(single, **options())
        with self.assertRaises(ValueError):
            page.publish(CSV, store="shop", sku="MISSING")

    def test_private_gates(self):
        baseline = {
            "check": ["BAG", "BOX", "PEN"],
            "deferred": [],
            "sent": 0,
            "orders": 0,
        }
        self.assertEqual(page.review(self.html, **options()), baseline)
        opts = options()
        opts["limit"] = 1
        self.assertEqual(
            page.review(self.html, **opts),
            {**baseline, "check": ["BAG"], "deferred": ["BOX", "PEN"]},
        )
        opts["watches"] = {"BOX": [1768003200000, 95000]}
        self.assertEqual(page.review(self.html, **opts)["check"], [])
        opts["watches"]["BOX"] = [1768003199999, 95000]
        self.assertEqual(page.review(self.html, **opts)["check"], ["BOX"])
        opts["watches"]["BOX"][1] -= 1
        self.assertEqual(page.review(self.html, **opts)["check"], [])
        for bad in (
            {"consent": False},
            {"consent": 1},
            {"limit": True},
            {"now": SAMPLE[1] - 1},
            {"until": SAMPLE[1]},
            {"store": "wrong"},
        ):
            with self.assertRaises(ValueError):
                page.review(self.html, **{**options(), **bad})

    def test_probe_compares_even_non_active_products(self):
        for index in (0, 1, 2, 3):
            opts = options()
            opts["sample"][2][index][2] -= 1
            with self.assertRaises(ValueError):
                page.review(self.html, **opts)
        opts = options()
        opts["sample"][2].reverse()
        self.assertEqual(page.review(self.html, **opts)["check"], ["BAG", "BOX", "PEN"])
        opts["sample"][0] += 1
        with self.assertRaises(ValueError):
            page.review(self.html, **opts)

    def test_malformed_or_inconsistent_page(self):
        mutations = [
            (b"95,000", b"94,000"),
            (b"90,000", b"99,000"),
            (b"2026-", b"2025-"),
            (b'"price":95000', b'"price":97000'),
            (b'"price":95000', b'"price":true'),
            (b'"price":95000', b'"price":95000,"price":95000'),
            (b'"KRW"', b'"USD"'),
            (b'"sku":"BAG"', b'"sku":"PEN"'),
            (b'"ow:toMs":1768089600100', b'"ow:toMs":false'),
            (b"schema.org", b"invalid.example"),
            (b"</body>", b"<script></script></body>"),
        ]
        for old, new in mutations:
            self.assertIn(old, self.html)
            with self.assertRaises(ValueError):
                page.read_page(self.html.replace(old, new, 1), store="shop")
        for bad in (
            self.html[:-1],
            self.html * 2,
            self.html + b" ",
            b"x" * (page.cal.LIMIT + 1),
            page.SCRIPT + b"null</script>",
            page.SCRIPT + b'{"itemListElement":[{}]}</script>',
        ):
            with self.assertRaises(ValueError):
                page.read_page(bad, store="shop")

    def test_invalid_csv_and_store(self):
        with self.assertRaises(ValueError):
            page.publish(CSV, store='"><script>')
        for raw in (
            CSV.replace(b"PEN", b"<p>"),
            CSV.replace(b"PEN", b"BAG"),
            CSV.replace(b"95000", b"999999"),
            CSV + b"private",
        ):
            with self.assertRaises(ValueError):
                page.publish(raw, store="shop")

    def test_current_sample_does_not_verify_past(self):
        # An internally consistent but different past survives this local check.
        changed = CSV.replace(
            b"PEN,1767484800000,1767484800100,120000,120000",
            b"PEN,1767484800000,1767484800100,90000,90000",
        )
        revised = page.publish(changed, store="shop")
        self.assertEqual(page.review(revised, **options())["check"], ["BAG", "BOX"])

    def test_command_line_round_trip_and_failure(self):
        result = cli(CSV, "page", "shop")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, self.html)
        read = cli(result.stdout, "read-page", "shop")
        self.assertEqual(read.stdout, page.digest.publish(CSV, store="shop") + b"\n")
        opts = options()
        data = [
            self.html.decode(),
            *(
                opts[k]
                for k in ("sample", "watches", "now", "until", "consent", "limit")
            ),
        ]
        body = page.encode(data)
        result = cli(body, "review-page", "shop")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), page.review(self.html, **opts))
        invalid = body.replace(b'{"BAG":', b'{"BAG":[],"BAG":')
        self.assertNotEqual(body, invalid)
        for raw, action in ((invalid, "review-page"), (self.html[:-1], "read-page")):
            result = cli(raw, action, "shop")
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr),
                (2, b'{"status":"hold"}\n', b""),
            )
