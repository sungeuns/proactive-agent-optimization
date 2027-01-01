"""Offline verification of the paired temporary Woo/Xvfb trial."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_display_shop as shop

run = shop.run


class DisplayShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = shop.read()
        cls.observed = shop.grade(cls.doc)

    def test_displayed_once_and_before_deadline(self):
        result = self.observed
        self.assertEqual((len(result["cases"]), result["carts"]), (13, 98))
        self.assertLessEqual(result["max_gap_ms"], 100)
        self.assertGreaterEqual(result["visible_ms"][0], 420)
        for arm, row in result["arms"].items():
            self.assertEqual((row["eligible"], row["controls"]), (6, 20))
            self.assertEqual(row["single"], 2 if arm == "current_html" else 6)
            for key in (
                "wrong",
                "unwanted",
                "late",
                "duplicates",
                "unrequested",
                "short",
            ):
                self.assertEqual(row[key], 0)
        self.assertLess(
            result["arms"]["band_html"]["rows"], result["arms"]["event_html"]["rows"]
        )

    def test_negative_controls_and_identical_band_contents(self):
        cases = self.observed["cases"]
        for name in (
            "deeper",
            "extension",
            "at_cap",
            "price",
            "expired",
            "stock",
            "denied",
            "withdraw",
        ):
            for row in cases[name].values():
                self.assertEqual(row["notifications"], 0)
        for name, count in (("restart", 1), ("both", 2), ("mixed", 1)):
            for arm, tally in cases[name].items():
                self.assertEqual(tally["single"], 0 if arm == "current_html" else count)
        for arm in ("band_html", "band_json"):
            self.assertEqual(cases["double_drop"][arm]["rows"], 2)
            self.assertEqual(cases["double_drop"][arm]["single"], 1)
            self.assertEqual(cases["deeper"][arm]["rows"], 1)
            self.assertEqual(cases["deeper"][arm]["candidates"], 0)

    def test_mutations_to_carts_timings_and_delivery_fail(self):
        for field in ("carts", "first", "packet", "screen", "retry"):
            doc = deepcopy(self.doc)
            case = doc["cases"][0]
            panel = case["screens"]["band_json"]
            if field == "carts":
                case["carts"][shop.SKUS[0]][1]["total"] += 1
            elif field == "first":
                case["sync"]["band_json"]["first"][1]["pending"] = {}
            elif field == "packet":
                case["sync"]["band_json"]["count"] += 1
            elif field == "screen":
                panel["samples"][0][1] = "unknown"
            else:
                panel["retry"][1]["cards"] = panel["first"][1]["cards"]
            with self.subTest(field=field), self.assertRaises(ValueError):
                shop.grade(doc)

    def test_band_decoders_reject_a_missing_drop_or_outside_private_amount(self):
        opening = dict(zip(shop.SKUS, run.base.H, strict=True))
        closing = dict(zip(shop.SKUS, run.base.A, strict=True))
        start, end = 1735660800000, 1735660801000
        packets = run.publish([(start, opening), (end, closing)])
        for arm in ("band_json", "band_html"):
            raw, count = packets[arm]
            self.assertEqual(
                run.decode(arm, raw, count, start, end, opening, run.CAPS),
                (closing, {shop.SKUS[0]}),
            )
            with self.assertRaises(ValueError):
                run.decode(arm, raw, count + 1, start, end, opening, run.CAPS)
            with self.assertRaises(ValueError):
                run.decode(
                    arm,
                    raw,
                    count,
                    start,
                    end,
                    opening,
                    dict.fromkeys(shop.SKUS, 98000),
                )
