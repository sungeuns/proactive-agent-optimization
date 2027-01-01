"""A public stream summary must work for all private registrations and fail on malformed evidence."""

import itertools
import json
import unittest

from optional import catch_renew_ambiguity as study


class PublicSummary(unittest.TestCase):
    def test_every_registration_in_small_streams(self):
        for interior in itertools.product((0, 1, 2, -1, -3), repeat=5):
            state = {}
            values = [1, *interior, 2]
            for b, price in enumerate(values):
                # A missing row and a rejected row must both count as a gap.
                rows = {} if price == 0 and b % 2 else {101: price}
                study.update(state, rows, 10 + b)
                if price <= 0:
                    continue
                for a in range(b):
                    if values[a] > 0:
                        self.assertEqual(
                            study.decide(state[101], 10 + a, 10 + b, price),
                            (study.h.label(values, a, b), study.h.seller(values, a, b)),
                        )

    def test_public_prior_gap_is_not_a_lifetime_block(self):
        state = {}
        for t, rows in enumerate(
            ({1: 2, 2: 2}, {2: -4}, {1: 1, 2: 1}, {1: -3, 2: -1}, {1: 1, 2: 2}), 1
        ):
            study.update(state, rows, t)
        self.assertEqual(study.decide(state[1], 1, 5, 1), ("unknown", True))
        self.assertEqual(study.decide(state[1], 3, 5, 1), ("hit", True))
        self.assertEqual(study.decide(state[2], 1, 5, 2), ("outside", False))

    def test_most_recent_gap_can_invalidate_a_normal(self):
        state = {}
        for t, rows in enumerate(({1: 2}, {1: -4}, {}, {1: 2}), 1):
            study.update(state, rows, t)
        self.assertEqual(study.decide(state[1], 1, 4, 2), ("unknown", False))
        for row in ((0, 4, 1), (0, 1, 0), (3, 3, 1), (0, 0, 100), (5, 0, 0)):
            with self.assertRaises(ValueError):
                study.decide(row, 1, 4, 2)

    def test_only_conflicting_discount_flags_allow_sensitivity_price(self):
        base = ("us", "USD", "10", "9", "10", "0")
        self.assertEqual(study.reason([]), ("absent", 0))
        self.assertEqual(
            study.reason([base, (*base[:3], "8", "20", "0")]), ("conflict", 0)
        )
        with self.assertRaises(ValueError):
            study.reason([base])
        for index, value, expected in (
            (1, "EUR", ("currency", 0)),
            (2, "", ("number", 0)),
            (3, "11", ("price_range", 0)),
            (4, "105", ("percent_range", 0)),
            (5, "1", ("free", 0)),
            (3, "10", ("equal_positive", -10)),
            (4, "0", ("lower_zero", 9)),
        ):
            row = base[:index] + (value,) + base[index + 1 :]
            self.assertEqual(study.reason([row]), expected)

    def test_ambiguous_or_impossible_observation_times_are_rejected(self):
        for state in ((1, 0, 0), (0, 1, 20), (True, 0, 0), (0, 2.5, 3)):
            with self.assertRaises(ValueError):
                study.decide(state, 1, 4, 2)


class AnonymousCounts(unittest.TestCase):
    def test_unknown_windows_and_underlying_evidence_are_distinct_units(self):
        report = study.verify()
        summary = report["overall"]
        self.assertEqual(
            summary["reference"], {"hit": 19920, "outside": 64056, "unknown": 24}
        )
        self.assertEqual(summary["strict"], {"hit": 19920, "outside": 0, "unknown": 0})
        self.assertEqual(
            summary["witness"], {"hit": 19920, "outside": 0, "unknown": 24}
        )
        self.assertEqual(report["autumn"]["gaps"]["windows"], 0)
        gaps = report["summer"]["gaps"]
        self.assertEqual(
            tuple(
                gaps[k]
                for k in (
                    "products",
                    "markets",
                    "product_markets",
                    "date_pairs",
                    "files",
                )
            ),
            (2, 8, 16, 2, 18),
        )
        self.assertEqual(gaps["cells"]["equal_positive"], 144)
        self.assertEqual(gaps["weighted"]["equal_positive"], 176)
        for kind in ("cells", "weighted"):
            self.assertEqual(sum(gaps[kind].values()), gaps[kind]["equal_positive"])
        self.assertEqual(
            gaps["posthoc_price_only"],
            {
                "same_selection": 24,
                "same_normal": 24,
                "hit": 24,
                "outside": 0,
                "unknown": 0,
            },
        )

    def test_default_checks_reject_impossible_or_extra_counts(self):
        for damage in (
            lambda p: p["regions"]["us"]["same"]["strict"].update(unknown=3),
            lambda p: p["gaps"].update(windows=1),
            lambda p: p["gaps"].update(products=True),
            lambda p: p["gaps"].update(raw=[]),
            lambda p: p["gaps"]["cells"].update(absent=1),
            lambda p: p["gaps"]["posthoc_price_only"].update(hit=20),
        ):
            doc = json.loads(study.FILE.read_bytes())
            damage(doc["panels"]["summer"])
            with self.assertRaises(ValueError):
                study.report(doc)
