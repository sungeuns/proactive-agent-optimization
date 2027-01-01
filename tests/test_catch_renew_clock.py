"""Compare against stored WooCommerce outputs from independent previous labs."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_clock as clock

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "results/measured"
MARKUP = json.loads((ARCHIVE / "catch-renew-markup.json").read_bytes())
HTML, OFFER = MARKUP["fragments"][:2]
END = json.loads(OFFER)["validThrough"]


def append_time(html, stamp, label=None):
    label = stamp if label is None else label
    return html + f' <time datetime="{stamp}">{label}</time>'


class TestOfferClock(unittest.TestCase):
    def test_active_in_stock_three_timezones(self):
        total = timed = 0
        zones = set()
        for shop in MARKUP["shops"]:
            zones.add(shop["versions"]["timezone"])
            for _, _, step in shop["steps"]:
                for _, state, (i, j), _ in step["body"]:
                    if not (state[3] and state[4]):
                        continue
                    html, offer = (MARKUP["fragments"][k] for k in [i, j])
                    self.assertEqual(clock.parse_price(html, "html"), (state[0], None))
                    end = state[6] * 1000 if state[6] else None
                    self.assertEqual(clock.parse_price(offer, "json"), (state[0], end))
                    total += 1
                    if end is not None:
                        timed += 1
                        stamp = json.loads(offer)["validThrough"]
                        self.assertEqual(
                            clock.parse_price(append_time(html, stamp), "html"),
                            (state[0], end),
                        )
        self.assertEqual(zones, {"Asia/Seoul", "America/New_York", "UTC"})
        self.assertEqual((total, timed), (153, 150))

    def test_shipping_zones_and_currency_before_price(self):
        records = json.loads((ARCHIVE / "catch-renew-dispatch.json").read_bytes())
        count = 0
        for study in records:
            for ev in study["data"]["events"]:
                for row in ev["slate"]["catalog"].values():
                    html = row["html"].split('<p class="price">')[1].split("</p>")[0]
                    obj = row["offer"]["offers"][0]
                    self.assertIn("shippingDetails", obj)
                    price = int(obj["price"])
                    self.assertEqual(clock.parse_price(html, "html"), (price, None))
                    self.assertEqual(
                        clock.parse_price(json.dumps(obj), "json"),
                        (price, row["until"]),
                    )
                    count += 1
        self.assertEqual(count, 63)

    def test_precise_deadline_only(self):
        obj = json.loads(OFFER)
        del obj["validThrough"]
        self.assertEqual(clock.parse_price(json.dumps(obj), "json"), (95000, None))
        self.assertIn("양쪽 모두", clock.compare(HTML, json.dumps(obj)))
        self.assertIn(
            "HTML에만", clock.compare(append_time(HTML, END), json.dumps(obj))
        )
        self.assertIn("Offer에만", clock.compare(HTML, OFFER))
        self.assertIn(
            "가격과 마감 일치",
            clock.compare(append_time(HTML, "2026-12-29T19:53:37Z"), OFFER),
        )
        self.assertIn(
            "마감이 다릅니다",
            clock.compare(append_time(HTML, "2026-12-29T19:53:38Z"), OFFER),
        )
        self.assertIn(
            "가격이 다릅니다", clock.compare(HTML.replace("95,000", "95,001"), OFFER)
        )

    def test_invalid_time_is_not_missing(self):
        for value in [
            "2026-12-30",
            "2026-12-30T04:53:37",
            "",
            "2026-12-30T04:53:37-00:00",
            "2026-12-30T04:53:37+00:60",
            "2026-12-30T04:53:37+15:00",
            "2026-02-30T04:53:37Z",
            "2026-12-30T24:53:37+09:00",
            "2026-12-30T04:53:60+09:00",
        ]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    clock.parse_price(append_time(HTML, value), "html")
                with self.assertRaises(ValueError):
                    clock.parse_price(OFFER.replace(END, value), "json")

    def test_no_ambiguous_woo_html(self):
        for value in [
            HTML * 2,
            "stray" + HTML,
            HTML + "<!--hidden-->",
            HTML.replace("95,000", "95,001", 1),
            HTML.replace("95,000", "95,00"),
            HTML.replace("120,000", "95,000"),
            HTML.replace("&#8361;", "€"),
            HTML.replace("<ins", "<del"),
            append_time(HTML, END, END[:10]),
            append_time(append_time(HTML, END), END),
        ]:
            with self.assertRaises(ValueError):
                clock.parse_price(value, "html")

    def test_no_ambiguous_woo_offer(self):
        obj = json.loads(OFFER)
        specs = obj["priceSpecification"]
        for patch in [
            {"@type": "Product"},
            {"price": True},
            {"price": "0095000"},
            {"price": 95000.0},
            {"priceCurrency": "USD"},
            {"price": "96000"},
            {"priceSpecification": specs[::-1]},
            {"priceSpecification": specs + specs[:1]},
            {"availability": "https://schema.org/OutOfStock"},
            {"priceValidUntil": "2030-12-30"},
            {"validFrom": END},
            {"validThrough": None},
            {"offers": [obj]},
        ]:
            with self.assertRaises(ValueError):
                clock.parse_price(json.dumps(obj | patch), "json")
        for raw in [
            '{"price":"95000",' + OFFER[1:],
            OFFER.replace('"95000"', "NaN", 1),
            OFFER * 2,
            OFFER.replace('"price":"95000"', '"price":"95001"', 1),
            json.dumps([obj]),
            "[" * 5000,
        ]:
            with self.assertRaises(ValueError):
                clock.parse_price(raw, "json")

    def test_offline_cli_discloses_neither_file_contents_nor_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            script = root / "clock.py"
            script.write_bytes(Path(clock.__file__).read_bytes())
            page = root / "private-page.html"
            offer = root / "private-offer.json"
            offer.write_text(OFFER)
            command = [
                sys.executable,
                "-I",
                "-B",
                "-S",
                script,
                "--html",
                page,
                "--json",
                offer,
            ]
            for data, rc in [
                (HTML.encode(), 0),
                (b"private-contents", 2),
                (b"\xff", 2),
                (HTML.encode() + b" " * 65536, 2),
            ]:
                page.write_bytes(data)
                result = subprocess.run(
                    command, cwd=root, capture_output=True, timeout=10, check=False
                )
                self.assertEqual(result.returncode, rc)
                for forbidden in (
                    b"private",
                    b"offerwatch.invalid",
                    b"95,000",
                    b"Traceback",
                    END.encode(),
                ):
                    self.assertNotIn(forbidden, result.stdout + result.stderr)
                if rc == 0:
                    self.assertIn("Offer에만", result.stdout.decode())
            self.assertEqual(set(root.iterdir()), {script, page, offer})
