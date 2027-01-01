"""Offline checks for the historical coupon replay. Only invented IDs are used."""

import json
import unittest

from optional import coupons as c


class CouponTests(unittest.TestCase):
    def test_only_fully_observed_known_selections(self):
        self.assertEqual(c.exclusions(("Type A", c.FIRST, c.CUT)), "unknown_selection")
        self.assertEqual(c.exclusions(("Type B", c.FIRST - 1, c.CUT)), "boundary")
        self.assertEqual(c.exclusions(("Type C", c.CUT, c.LAST + 1)), "boundary")
        self.assertIsNone(c.exclusions(("Type C", c.CUT, c.LAST)))
        with self.assertRaises(ValueError):
            c.exclusions(("Type B", c.CUT, c.CUT - 1))

    def test_distinct_prior_days_and_no_same_day_leakage(self):
        maps = {"all": {"x", "y"}, "one": {"z"}}
        start = c.CUT
        old = [
            (start - 2, "h", "x", True),
            (start - 2, "h", "y", False),
            (start - 5, "h", "y", True),
        ]
        rows = [(start + i, "h", "z", True) for i in range(20)]
        result = list(c.rank("r", {"h"}, maps, old, start))
        self.assertEqual(result, list(c.rank("r", {"h"}, maps, old + rows, start)))
        _, selected, n = result[0]
        self.assertEqual(n, 2)
        self.assertEqual(selected["frequency"], ["all", "one"])

    def test_collapsing_a_coupon_can_change_first_choice(self):
        maps = {"multi": {"x", "y"}, "other": {"z"}}
        history = [(c.FIRST + i, "other", "x", False) for i in range(10)]
        history.extend([(c.FIRST + i, "h", "y", False) for i in range(5)])
        history.extend([(c.FIRST + i, "h", "z", False) for i in range(3)])
        choices = {
            h: r for h, r, _ in c.rank("r", {"h", "other"}, maps, history, c.CUT)
        }
        self.assertEqual(choices["h"]["representative"][0], "other")
        self.assertEqual(choices["h"]["frequency"][0], "multi")
        self.assertEqual(choices["other"]["rotated"], choices["h"]["frequency"])

    def test_same_code_in_two_campaigns_is_not_interchangeable(self):
        windows = {"a": ("Type B", c.CUT, c.CUT + 2), "b": ("Type C", c.CUT, c.CUT + 5)}
        uses = [
            ("a", "other", "m", c.CUT),
            ("a", "h", "m", c.CUT + 3),
            ("a", "h", "m", c.CUT + 2),
            ("a", "h", "m", c.CUT + 1),
            ("b", "h", "m", c.CUT + 3),
        ]
        first, excluded = c.labels(
            windows,
            {"a": {"h"}, "b": {"h"}},
            {"a": {"m": {"x"}}, "b": {"n": {"x"}}},
            uses,
        )
        self.assertEqual(first, {("a", "h", "m"): c.CUT + 1})
        self.assertEqual(
            excluded,
            {"unassigned": 1, "unmapped": 1, "outside_dates": 1, "additional_rows": 1},
        )

    def test_end_day_and_strict_delay(self):
        eligible = {"e": 17, "f": 18}
        choices = {r: ["e", "f"] for r in c.RULES}
        row = c.tally(eligible, choices, 10, 18, 3)
        self.assertEqual(row["slots"], 2)
        self.assertEqual(row["frequency_any"], 1)
        self.assertEqual(row["frequency_covered"], 2)
        self.assertEqual(row["frequency_after_7"], 1)
        self.assertEqual(row["frequency_exclude_end"], 1)

    def test_abstention_controls_have_equal_expected_volume(self):
        result = c.attention(
            [(2, True, True, 1), (9, False, False, 1), (1, True, False, 0)], 2
        )
        picked = result["past_use_days_2"]
        self.assertEqual(picked["slots"], 1)
        self.assertEqual(picked["covered"], 1)
        self.assertAlmostEqual(picked["uniform_slots_expected"], 1 / 3)
        self.assertAlmostEqual(picked["uniform_both_expected"], 1 / 3)
        self.assertEqual(result["days_10"]["slots"], 0)

    def test_launch_day_excluded_multiple_lines_and_no_personal_keys(self):
        result = c.analyze(
            source_rows={},
            windows={"ten": ("Type B", c.CUT, c.CUT + 7)},
            membership=[("ten", "private-key"), ("ten", "private-key")],
            mapping=[("ten", "code", "p"), ("ten", "code", "p"), ("ten", "same", "s")],
            uses=[
                ("ten", "private-key", "code", c.CUT + 1),
                ("ten", "private-key", "same", c.CUT),
            ],
            history=[
                (c.CUT - 1, "private-key", "p", False),
                (c.CUT + 1, "private-key", "p", True),
                (c.CUT + 1, "private-key", "p", True),
                (c.CUT + 1, "private-key", "s", True),
            ],
        )
        late = result["panels"]["late"]
        self.assertEqual(late["counts"]["launch_day"], 1)
        self.assertEqual(late["counts"]["opportunities"], 2)
        self.assertEqual(late["counts"]["with_coupon_discount_2"], 1)
        self.assertEqual(late["exploratory"]["past_use_days_0"]["slots"], 0)
        self.assertEqual(late["one"]["frequency_after_1"], 0)
        self.assertEqual(late["one"]["frequency_covered"], 1)
        self.assertNotIn("private-key", json.dumps(result))

    def test_saved_counts_reconcile(self):
        data = json.loads(c.OUTPUT.read_text(encoding="utf8"))
        self.assertEqual(data["sha256"], c.HASHES)
        used = sum(data["redemption_exclusions"].values())
        for part in data["panels"].values():
            counts = part["counts"]
            used += counts["later_redemptions"] + counts["launch_day"]
            for prefix in ("mapped", "with_coupon_discount"):
                self.assertEqual(
                    sum(counts[f"{prefix}_{k}"] for k in range(3)),
                    counts["later_redemptions"],
                )
            self.assertEqual(part["one"]["slots"], counts["assignments"])
            self.assertEqual(
                part["exploratory"]["days_0"]["uniform_both_expected"],
                part["one"]["uniform_expected"],
            )
            for key in ("one", "three"):
                section = part[key]
                for rule in c.RULES:
                    self.assertEqual(
                        section["frequency_covered"]
                        + section[f"{rule}_gain"]
                        - section[f"{rule}_loss"],
                        section[f"{rule}_covered"],
                    )
                    hits = [section[f"{rule}_covered"]] + [
                        section[f"{rule}_after_{d}"] for d in c.DELAYS[1:]
                    ]
                    self.assertEqual(hits, sorted(hits, reverse=True))
        self.assertEqual(used, data["source_rows"]["redemption_rows"])
