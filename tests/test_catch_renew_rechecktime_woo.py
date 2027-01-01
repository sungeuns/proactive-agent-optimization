"""Recheck timers from two frozen test stores. No PHP process or sleeping."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_rechecktime_woo as timers
from tools import offerwatch_renew_rechecktime as local


class WooRecheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.run", side_effect=AssertionError("offline only")):
            cls.data = timers.read()
            cls.scores = timers.audit(cls.data)

    def test_cart_truth_and_all_three_listing_estimates(self):
        self.assertEqual(
            self.scores["accepted"],
            dict(zip(timers.PHASES, [12, 16, 6, 20, 26, 36, 46], strict=True)),
        )
        for method, fp in [("flags", 174), ("maximum", 108), ("now", 0)]:
            self.assertEqual(
                self.scores["current"][method],
                {"tp": 162, "fp": fp, "tn": 174 - fp, "fn": 0},
            )
        self.assertEqual(self.scores["cost"]["listing"]["calls"], 14)

    def test_first_slot_before_and_after_changes(self):
        for quantity, simple, total in ((1, 12, 12), (2, 10, 14), (3, 4, 14)):
            grouped = self.scores["rebookByQuantity"][quantity]
            self.assertEqual(grouped["earliest"], {"first": simple, "targets": total})
            self.assertEqual(grouped["estimate"], {"first": total, "targets": total})
        selected = self.scores["firstCheck"]
        for phase, method, n, correct, early, late, denied in (
            ("initial", "earliest", 34, 12, 18, 4, 20),
            ("initial", "estimate", 34, 22, 6, 6, 6),
            ("rebook", "earliest", 40, 26, 14, 0, 14),
            ("rebook", "estimate", 40, 40, 0, 0, 0),
        ):
            self.assertEqual(
                selected[phase][method],
                {
                    "targets": n,
                    "first": correct,
                    "early": early,
                    "late": late,
                    "denied": denied,
                    "never": 2,
                    "unscheduled": 0,
                },
            )

    def test_early_release_does_not_survive_rebooking(self):
        samples = self.data["shops"][0]["samples"]
        pair = ("OW-F", 2)
        self.assertEqual(
            [timers.predicted(s, pair, "estimate") for s in samples],
            ["last", "now", "new", "new", "new", "now", "now"],
        )
        self.assertEqual(
            [timers.predicted(s, ("OW-E", 1), "estimate") for s in samples],
            ["first", "renewed", "renewed", "renewed", "now", "now", "now"],
        )
        for sample in samples:
            self.assertIsNone(timers.predicted(sample, ("OW-H", 3), "estimate"))

    def test_changes_are_essential_even_when_first_check_improves(self):
        scores = self.scores["postHocQueue"]
        self.assertEqual(scores["estimate"]["first"], 28)
        self.assertEqual(scores["earliest"]["first"], 30)
        self.assertEqual(scores["estimateWithEvents"]["first"], 34)
        self.assertEqual(scores["estimateWithEvents"]["checks"], 44)
        self.assertEqual(scores["screenAfterEventOrTimer"]["carts"], 34)
        self.assertEqual(scores["screenAfterEventOrTimer"]["denied"], 0)
        for entry in scores.values():
            self.assertEqual((entry["noTimer"], entry["found"]), (2, 34))

    def test_dropping_the_early_release_can_hide_a_short_window(self):
        events = self.scores["postHocMissingEvents"]
        self.assertEqual(len(events), 7)
        for mask, row in events.items():
            with self.subTest(mask=mask):
                first = 34
                if "release" in mask:
                    first = 28 if "replacement" in mask else 30
                self.assertEqual((row["first"], row["found"]), (first, 34))

    def test_each_store_separately(self):
        for rep, store in enumerate(self.data["shops"]):
            truth = timers.validate(store, rep)
            self.assertEqual(sum(sum(row.values()) for row in truth), 81)
            outcome = timers.replay(store["samples"], truth, "estimate", True, True)
            self.assertEqual((outcome["first"], outcome["carts"]), (17, 17))
            self.assertEqual(outcome["productTimes"], 13)

    def test_python_and_php_agree_on_first_board_and_changed_deadlines(self):
        # Independent Python evaluator receives only the synthetic input template.
        due = timers.cases.DUE
        groups = {
            sku: [(minutes * 60, q) for q, minutes in holds]
            for sku, holds in timers.cases.HOLDS.items()
        }
        for phase, seconds in timers.STARTS.items():
            if phase == "extend":
                groups["OW-E"] = [(85, 3)]
                groups["OW-F"] = [(60, 1)]
            if phase == "rebook":
                groups["OW-F"].append((103, 2))
                groups["OW-G"] = [(103, 3)]
            for sku, entries in groups.items():
                remaining = [
                    ((deadline - seconds) * 1000, qty)
                    for deadline, qty in entries
                    if deadline > seconds
                ]
                if not remaining:
                    continue
                for q in timers.cases.QUANTITIES:
                    delay = local.evaluate(remaining, 3, q, 1000, 300000, 0)["ready"]
                    for store in self.data["shops"]:
                        sample = store["samples"][timers.PHASES.index(phase)]
                        result = timers.predicted(sample, (sku, q), "estimate")
                        self.assertEqual(
                            delay,
                            0 if result == "now" else (due[result] - seconds) * 1000,
                        )

    def test_untrusted_artifacts_and_leaked_fields(self):
        for name, mutate in [
            ("metadata", lambda d, s, c: d["sources"].clear()),
            ("order", lambda d, s, c: d["shops"].reverse()),
            ("quantity", lambda d, s, c: c.update(requested=True)),
            ("cart", lambda d, s, c: c["receipt"].update(status=201)),
            ("clock", lambda d, s, c: c.update(begin=s["observed"] - 1)),
            (
                "expired",
                lambda d, s, c: s["probe"]["estimate"]["rows"]["OW-A"].reverse(),
            ),
            ("listing", lambda d, s, c: s["probe"]["listing"]["rows"]["OW-A"].clear()),
            ("missing", lambda d, s, c: s["carts"].pop()),
            ("sql", lambda d, s, c: s["probe"]["estimate"].update(queries=0)),
            ("extra", lambda d, s, c: s.update(order_id=1)),
        ]:
            with self.subTest(name=name):
                data = deepcopy(self.data)
                first = data["shops"][0]["samples"][0]
                mutate(data, first, first["carts"][0])
                with self.assertRaises(ValueError):
                    timers.audit(data)


if __name__ == "__main__":
    unittest.main()
