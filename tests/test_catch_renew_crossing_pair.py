"""Reconstruct the crossed trial entirely from its local record."""

import unittest
from unittest.mock import patch

from optional import catch_renew_crossing_pair as pair


def first_group(doc):
    return doc["runs"][0]["worlds"]["plain"]["groups"]["04524"]


class PairedFormatTests(unittest.TestCase):
    def test_replay(self):
        samples = pair.verified()
        summary = pair.summary(samples)
        self.assertEqual(summary["stats"], pair.core.stats(samples))
        for method in pair.METHODS:
            self.assertEqual(len(samples[method]), 24)
            stats = summary["stats"][method]
            self.assertEqual(
                (stats["eligible"], stats["wrong"], stats["prechecked"]), (88, 0, 0)
            )
            self.assertTrue(all(not r["fail"] for r in samples[method]))
            self.assertEqual(stats["requests"], 24 + stats["device_requests"])
            self.assertEqual(
                stats["correct"], sum(len(x["hits"]) for x in samples[method])
            )
        for block, (correct, brief, counts) in zip(
            summary["installations"],
            [
                ((5, 2), (9, 12), (1, 2, 3)),
                ((2, 1), (13, 17), (0, 5, 1)),
            ],
            strict=True,
        ):
            self.assertEqual(
                tuple(block["stats"][m]["correct"] for m in pair.METHODS), correct
            )
            self.assertEqual(
                tuple(block["stats"][m]["brief"] for m in pair.METHODS), brief
            )
            self.assertEqual(
                tuple(block["json_blocks"][k] for k in ("win", "tie", "loss")), counts
            )
            self.assertEqual(sum(counts), 6)
        self.assertEqual(sum(summary["json_blocks"].values()), 12)

    def test_pin_checks(self):
        for attr, value in (
            ("CAPTURE", "0" * 64),
            ("PINS", {pair.PLAN: "0" * 64}),
            ("PINS", {pair.LIVE: "0" * 64}),
        ):
            with (
                self.subTest(attr=attr),
                patch.object(pair, attr, value),
                self.assertRaises(ValueError),
            ):
                pair.verified()
        doc = pair.read()
        doc["hashes"][pair.app.APP] = "0" * 64
        with self.assertRaisesRegex(ValueError, "capture harness"):
            pair.validate(doc)

    def test_contains_exactly_two_ordered_installations(self):
        for mutate in (
            lambda d: d["runs"].pop(),
            lambda d: d["runs"].reverse(),
            lambda d: d["runs"][1].__setitem__("end", [0, 0, True]),
            lambda d: d["runs"][1]["worlds"]["fee"]["groups"].pop("63122"),
            lambda d: d.__setitem__("browser", "unknown"),
        ):
            doc = pair.read()
            mutate(doc)
            with self.assertRaises(ValueError):
                pair.validate(doc)

    def test_paired_order_and_fresh_cart(self):
        for mutate in (
            lambda g: g.__setitem__("fail", True),
            lambda g: g["public"]["rates"].__setitem__("04524", 4001),
            lambda g: g["bills"]["OW-A"].__setitem__("shipping", 1),
            lambda g: g["records"][0].__setitem__("method", "history-json"),
            lambda g: g["records"].reverse(),
            lambda g: g["records"].pop(),
            lambda g: g["records"][0]["live"]["OW-A"][1].__setitem__("total", 99999),
            lambda g: g["records"][0]["wire"][0].__setitem__("sha", "0" * 64),
            lambda g: g["records"][0]["page"].__setitem__("blank", False),
        ):
            doc = pair.read()
            mutate(first_group(doc))
            with self.assertRaises(ValueError):
                pair.validate(doc)

    def test_vote_counts_not_screen_totals(self):
        def scores(items):
            return [
                {"rep": 0, "name": "plain", "zone": i // 2, "correct": v}
                for i, v in enumerate(items)
            ]

        a, b = pair.METHODS
        data = {a: scores([0, 3, 2, 1, 1, 0]), b: scores([1, 1, 1, 2, 1, 1])}
        self.assertEqual(pair.outcomes(data), {"win": 1, "tie": 1, "loss": 1})
        data[b].pop()
        with self.assertRaises(ValueError):
            pair.outcomes(data)


if __name__ == "__main__":
    unittest.main()
