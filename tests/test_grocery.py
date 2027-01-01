"""In-memory price controls and arithmetic checks on saved public aggregates."""

import json
import unittest
from collections import Counter, defaultdict

from optional import grocery


class GroceryTests(unittest.TestCase):
    def test_price_cells_fail_closed(self):
        counts, slot = Counter(), defaultdict(dict)
        grocery.record(slot, 1, 1, "5.09", counts)
        self.assertEqual(slot[1][1], 509)
        grocery.record(slot, 1, 1, "5.00", counts)
        grocery.record(slot, 1, 2, "NaN", counts)
        self.assertEqual(slot[1], {1: 0, 2: 0})
        self.assertEqual(counts["duplicates"], 1)
        with self.assertRaises(ValueError):
            grocery.record(slot, 1, 3, "4.999", counts)

    def test_match_uses_current_price_and_never_reuses_an_observation(self):
        drops = [(90, 3), (90, 1), (90, 2)]
        controls = [(90, 7), (99, 8), (100, 9)]
        self.assertEqual(list(grocery.match(drops, controls)), [(1, 7), (2, 8)])
        self.assertEqual(list(grocery.match(drops, controls, exact=True)), [(1, 7)])

    def test_missing_endpoint_never_substitutes_next_available_observation(self):
        panel = [
            {1: {1: 100, 2: 90}},
            {1: {1: 90, 2: 90}},
            {1: {2: 99}},
            {1: {1: 100, 2: 90}},
        ]
        out = grocery.analyze(panel, {}, (1, 2))
        self.assertEqual(out["thresholds_by_lag"]["1"]["10"]["drops"], 1)
        self.assertEqual(out["thresholds_by_lag"]["1"]["10"]["unknown"], 1)
        self.assertEqual(out["thresholds_by_lag"]["2"]["10"]["back_exactly"], 1)
        self.assertEqual(out["matched_by_lag"]["1"]["incomplete"], 1)
        self.assertEqual(
            out["matched_by_lag"]["1"]["observed_stable_rise_in_incomplete"], 1
        )
        self.assertEqual(out["matched_by_lag"]["2"]["drop_only"], 1)

    def test_only_adjacent_slots_and_identical_items(self):
        panel = [{1: {1: 100}}, {}, {1: {1: 90}, 2: {2: 81}}, {1: {1: 81}, 2: {2: 81}}]
        out = grocery.analyze(panel, {}, (1,))
        self.assertEqual(out["observations"]["adjacent"], 2)
        self.assertEqual(out["thresholds_by_lag"]["1"]["10"]["drops"], 1)
        self.assertEqual(out["matched_by_lag"]["1"]["matched"], 0)

    def test_recheck_budget_and_unavailable_outcome(self):
        before = {1: dict.fromkeys(range(19), 100)}
        now = {1: {**before[1], 0: 90}}
        missing = {1: {k: 100 for k in range(1, 19)}}
        for final in (before, missing):
            result = grocery.evaluate([before, now, final], split=1)
            self.assertEqual(result["test"]["budget"], 1)
            self.assertEqual(result["test"]["candidates"], 19)
            for name in ("drop", "combined"):
                arm = result["arms"][name]
                self.assertEqual(arm["detected"], int(final is before))
                self.assertEqual(arm["missing"], int(final is missing))

    def test_seller_ranking_only_uses_completed_training_transitions(self):
        start = {1: dict.fromkeys(range(10), 100)}
        history = grocery.seller_history([start, {1: {**start[1], 8: 110}}])
        now = grocery.positive(start)
        arms, drops = grocery.choose(2, {}, now, history)
        self.assertFalse(drops)
        self.assertEqual(arms["seller"], {(1, 8)})
        self.assertEqual(arms["combined"], arms["seller"])
        self.assertEqual(arms["lottery"], arms["drop"])

    def test_recheck_harms_share_the_same_denominator(self):
        data = json.loads(grocery.REPORT.read_bytes())["appliances_six_hourly"][
            "rechecks"
        ]
        totals = data["test"]
        self.assertEqual(data["train_slots"] + totals["slots"] + 1, 324)
        self.assertEqual(totals["budget"], 16629)
        for name, arm in data["arms"].items():
            self.assertEqual(arm["checks"], totals["budget"])
            self.assertEqual(arm["detected"] + arm["missed"], totals["rises"])
            self.assertEqual(
                arm["detected"] + arm["nonrises"] + arm["missing"], arm["checks"]
            )
            self.assertEqual(
                sum(b[name] for b in data["nine_day_blocks"].values()), arm["detected"]
            )
            for ref in ("lottery", "seller"):
                old = data["arms"][ref]
                self.assertEqual(
                    arm["detected"] - old["detected"],
                    arm["gained_vs_" + ref] - arm["lost_vs_" + ref],
                )
                self.assertEqual(
                    arm["missing"] - old["missing"],
                    arm["new_unknown_vs_" + ref] - arm["displaced_unknown_vs_" + ref],
                )

    def test_public_aggregates(self):
        report = json.loads(grocery.REPORT.read_bytes())
        self.assertEqual(report["fresh_daily"]["empty_days_of_month"], [29, 30])
        self.assertEqual(report["appliances_six_hourly"]["slots"], 324)
        for panel in report.values():
            src = panel["source"]
            self.assertEqual(src["duplicates"], 0)
            self.assertEqual(
                src["cells"] - src["missing_or_zero"], panel["observations"]["positive"]
            )
            for lag, levels in panel["thresholds_by_lag"].items():
                self.assertLessEqual(levels["20"]["drops"], levels["10"]["drops"])
                self.assertLessEqual(levels["10"]["drops"], levels["5"]["drops"])
                for counts in levels.values():
                    self.assertEqual(
                        counts["observed"] + counts["unknown"], counts["drops"]
                    )
                    self.assertLessEqual(
                        counts["back_exactly"], counts["back_to_prior_or_higher"]
                    )
                    self.assertLessEqual(
                        counts["back_to_prior_or_higher"]
                        + counts["still_at_threshold"],
                        counts["observed"],
                    )
                for arm in (
                    "matched_by_lag",
                    "strict_price_match_by_lag",
                    "without_largest_item_by_lag",
                ):
                    paired = panel[arm][lag]
                    self.assertLessEqual(paired["matched"], levels["10"]["drops"])
                    self.assertEqual(
                        paired["complete"] + paired["incomplete"], paired["matched"]
                    )
                    self.assertEqual(
                        sum(
                            paired[k]
                            for k in ("both", "drop_only", "stable_only", "neither")
                        ),
                        paired["complete"],
                    )
                    self.assertLessEqual(
                        paired["incomplete"],
                        paired["missing_drop"] + paired["missing_stable"],
                    )
                    if arm == "strict_price_match_by_lag":
                        self.assertEqual(paired["same_price"], paired["matched"])


if __name__ == "__main__":
    unittest.main()
