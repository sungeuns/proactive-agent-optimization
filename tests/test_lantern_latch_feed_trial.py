"""Exercise seller TSV, JavaScript history and both unmodified device readers."""

import shutil
import unittest
from unittest.mock import patch

from optional import lantern_latch_feed_trial as trial


@unittest.skipUnless(shutil.which("node"), "Optional Node.js seller cross-check")
class LatchFeedTrial(unittest.TestCase):
    def test_result_matches_prior_carts_and_woo_adapter(self):
        report = trial.report()
        self.assertEqual(trial.OUT.read_bytes(), trial.canonical(report))
        for name, windows, carts, new, ends, last in (
            ("repeat", 300, 200, 6177, 4274, 3384),
            ("gap", 32, 240, 66, 47, 57),
        ):
            data = report[name]
            self.assertEqual(data["windows"], windows)
            self.assertEqual(data["controls"], carts)
            self.assertEqual(data["comparisons"], windows * 8 * 12)
            self.assertEqual(data["rechecks"], new)
            self.assertEqual(data["no_entry"], windows * 8 * 12 - new)
            self.assertEqual(data["endpoints_only"], ends)
            self.assertEqual(data["last_two"], last)
        for policy, expected in (
            ("recent_4", [5279, 0, 483, 481]),
            ("even_4", [2872, 1349, 1314, 708]),
            ("recent_8", [5827, 0, 98, 318]),
            ("even_8", [4263, 971, 816, 193]),
        ):
            self.assertEqual(
                [
                    sum(
                        report[k]["sampled"][policy][outcome] for k in ("repeat", "gap")
                    )
                    for outcome in ("exact", "early", "late", "missed")
                ],
                expected,
            )
        shipping = report["shipping"]
        for key in ("rows", "missing_amount", "held", "explicit_zero_rechecks"):
            self.assertEqual(shipping[key], 84)
        self.assertEqual(shipping["IN_STOCK"], 78)
        self.assertEqual(shipping["OUT_OF_STOCK"], 6)

    def test_thinning_can_mix_two_separate_discounts(self):
        path = [101, 99, 98, 99, 101, 98]
        self.assertEqual(trial.sampled_origin(path, 100, range(6)), 6)
        even = trial.sampled_positions(len(path), 3, "even")
        self.assertEqual(even, [0, 2, 5])
        self.assertEqual(trial.sampled_origin(path, 100, even), 3)
        latest = trial.sampled_positions(len(path), 3, "recent")
        self.assertEqual(trial.sampled_origin(path, 100, latest), 6)
        self.assertIsNone(trial.sampled_origin(path, 97, even))

    def test_new_entry_replaces_first_and_corrupt_price_is_rejected(self):
        path = [101, 100, 99, 101, 100, 99]
        files = [
            trial.HEADER + f"\nL1\t90 KRW\tin_stock\tKR:{p - 90} KRW" for p in path
        ]
        row = next(trial.run([files], [100]))["L1"]
        self.assertEqual(trial.verify(row, path, 100), 5)
        self.assertTrue(row["latestOnly"])
        self.assertFalse(row["lastTwo"])
        # Changing the high price by one won leaves the decision unaltered.
        for key in ("publicJson", "publicHtml"):
            changed = row[key].replace("101", "102")
            self.assertNotEqual(row[key], changed)
            with self.subTest(key=key), self.assertRaises(ValueError):
                trial.verify(dict(row, **{key: changed}), path, 100)
        with self.assertRaises(ValueError):
            trial.verify(dict(row, origin=2), path, 100)
        with self.assertRaises(ValueError):
            trial.verify(dict(row, publicHtml=row["publicJson"]), path, 100)

    def test_bad_seller_shipping_cannot_redefine_cart_truth(self):
        records = trial.repeat.trial.load("repeat")["record"]["rows"][:2]
        group = [(r["full"][1][0]["state"], r["truth"]) for r in records]
        project = trial.project

        def wrong(state):
            first = project(state).splitlines()
            row, amount = first[1].rsplit(":", 1)
            first[1] = f"{row}:{int(amount.split()[0]) + 1} KRW"
            return "\n".join(first)

        with patch.object(trial, "project", wrong), self.assertRaises(ValueError):
            trial.measure([group])
