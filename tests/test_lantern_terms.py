"""Pair published facts, native price writes, carts, inactive controls and rendered frames."""

import copy
import unittest
from pathlib import Path

from optional import lantern_terms_replay as replay
from optional import lantern_terms_trial as trial
from tools import lantern_terms as fees
from tools import lantern_terms_local as local

BASE = Path(__file__).resolve().parents[1] / "examples/lantern"
VALID = (BASE / "terms-valid.csv").read_bytes()
BAD = (BASE / "terms-review.csv").read_bytes()


class Merchant(unittest.TestCase):
    def test_boundary(self):
        for minimum in (1, 2, 10000, 100000000):
            for amount in {
                1,
                max(1, minimum - 1),
                minimum,
                min(minimum + 1, 100000000),
            }:
                expected = 0 if amount >= minimum else 3000
                self.assertEqual(fees.charge(amount, 3000, minimum), expected)
                raw = fees.publish(3000, minimum, 50, 52, approved=True)
                for at in (50, 51):
                    self.assertEqual(fees.check(raw, amount, amount, at), expected == 0)
                for at in (49, 52, True):
                    with self.assertRaises(ValueError):
                        fees.check(raw, amount, amount, at)

    def test_bad_amount_and_policy(self):
        for n in (-1, False, 0.5, None, "2", 100000001):
            with self.assertRaises(ValueError):
                fees.charge(1, n, 1)
            with self.assertRaises(ValueError):
                fees.publish(1, n, 10, 30, approved=True)
        raw = fees.publish(0, 100, 10, 20, approved=True)
        for x in (
            raw + b" ",
            b"[]",
            b"{}",
            raw.replace(b"KRW", b"USD"),
            raw.replace(b'{"fee"', b'{"fee":0,"fee"'),
        ):
            with self.assertRaises(ValueError):
                fees.check(x, 100, 100, 11)
        with self.assertRaises(ValueError):
            fees.block(0, 100000, "attr")
        with self.assertRaises(ValueError):
            fees.publish(0, 1, 10, 20)

    def test_offline_validation(self):
        out = local.prepare(VALID, "shop.example.com", approved=True)
        self.assertEqual(set(out), {"pricebuddy.json", "seller.json"})
        self.assertNotIn(b"price_adjustments", out["pricebuddy.json"])
        self.assertIn(b".ow-shipping|data-krw", out["pricebuddy.json"])
        self.assertIn(
            b'data-krw="0"', fees.block(0, 100000, "attr", approved=True).encode()
        )
        self.assertNotIn("data-krw", fees.block(None, None, "attr", approved=True))
        self.assertEqual(
            [x["sku"] for x in local.preview(BAD) if x["action"] == "hold"],
            ["TEA", "MUG"],
        )
        with self.assertRaises(ValueError):
            local.prepare(VALID, "shop.example.com", approved=1)
        for data in (
            BAD,
            b"",
            VALID + VALID,
            VALID.replace(b"TEA", b"MUG"),
            VALID.replace(b"100000", b"-5"),
            VALID.replace(b"BAG", b"<tag>"),
            VALID.replace(b"3000", b"03000"),
        ):
            with self.assertRaises(ValueError):
                local.prepare(data, "shop.example.com", approved=True)
        for d in (
            "example",
            "https://shop.example.com",
            "1.2.3.4",
            "bad..shop.test",
            "-bad.example",
            "<test>.com",
            "buyer@shop.example",
            "test.shop:9999",
            "a." * 130 + "com",
        ):
            with self.assertRaises(ValueError):
                fees.store(d, "attr")


class Timed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.load()
        cls.stats = trial.verify(cls.doc)

    def test_measured(self):
        for k, shown in zip(trial.MODES, [4, 14, 16, 0, 20, 20], strict=True):
            s = self.stats[k]
            self.assertEqual([s["shown"], s["wrong"], s["page"]], [shown, 0, 77])
            self.assertEqual(len(s["traces"]["LOC04"]), 2)
        self.assertEqual(self.stats["line"]["bytes"], self.stats["focus"]["bytes"])
        self.assertEqual(
            self.stats["focus"]["traces"]["LOC21"][1]["raw"], "결제 시 확인"
        )
        self.assertTrue(self.stats["focus"]["traces"]["LOC21"][1]["notified"])
        self.assertFalse(self.stats["focus"]["traces"]["LOC21"][2]["notified"])

    def test_detect_changes(self):
        for mutate in (
            lambda c: c["reads"][1]["users"][2]["db"].update(current=1),
            lambda c: c["reads"][5]["users"][2]["wire"].update(bytes=1),
            lambda c: c["stages"][6]["control"][1].update(total=99999),
            lambda c: c["stages"][3].pop("revoked"),
            lambda c: next(x for x in c["reads"][20]["users"] if "screen" in x).pop(
                "screen"
            ),
            lambda c: next(x for x in c["reads"][20]["users"] if "rates" in x)["rates"][
                0
            ].update(digest=""),
        ):
            bad = copy.deepcopy(self.doc)
            mutate(bad["cases"][0])
            with self.assertRaises(ValueError):
                trial.verify(bad)

    def test_stale_rates(self):
        for fault, n in zip(
            ("fresh", "absent", "expired", "paid", "common", "free"),
            (20, 20, 20, 18, 0, 20),
            strict=True,
        ):
            result = replay.replay(self.stats, fault)
            self.assertEqual(result["fallback"]["valid"], n)
            self.assertEqual(result["always"]["carts"], 77)
            for row in result.values():
                self.assertEqual(row["carts"], row["valid"] + row["extra"])


class Import(unittest.TestCase):
    def test_native(self):
        for spaced in (False, True):
            s = replay.verify(replay.load(spaced), spaced)
            self.assertEqual(
                [s[k]["early"] for k in replay.first.ARMS], [18, 18, 26, 0, 26, 0]
            )
            self.assertEqual(s["attr3"]["confirmed"], 26)
            self.assertEqual(s["attr0"]["confirmed"], 0 if spaced else 21)
            self.assertEqual(s["words3"]["confirmed"], 8 if spaced else 24)

    def test_corruption(self):
        for field, v in (
            ("unit", 100001),
            ("created", 0),
            ("page_fee", None),
            ("notified", True),
        ):
            data = replay.load(True)
            data["rows"][0][field] = v
            with self.assertRaises(ValueError):
                replay.verify(data, True)
