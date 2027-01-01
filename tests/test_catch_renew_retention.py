"""Properties of offline seller history compression, including gaps and changing normal prices."""

import itertools
import json
import unittest

from optional import catch_renew_retention as study


class Retention(unittest.TestCase):
    def test_all_five_step_histories(self):
        # Independent forward pass updates one normal price, including its invalidation.
        for history in itertools.product((0, 1, 2, -1, -3), repeat=5):
            path = (1, *history, 2)
            observed = study.policies(path, 0, 6, (4, 3, 1))
            latest = 0
            runs = []
            for price in history:
                if price <= 0:
                    latest = -price
                if not runs or runs[-1] != price:
                    runs.append(price)
            self.assertEqual(observed["latest_normal"], (latest > 2, int(latest > 0)))
            self.assertEqual(observed["runs_all"], (latest > 2, len(runs)))
            self.assertEqual(observed["all"], (latest > 2, 5))
            for k in study.DEPTHS:
                for key, data in (("tail", history), ("runs", runs)):
                    latest = 0
                    for price in data[-k:]:
                        if price <= 0:
                            latest = -price
                    self.assertEqual(
                        observed[f"{key}_{k}"], (latest > 2, min(len(data), k))
                    )

    def test_boundaries_must_not_leak_into_replay(self):
        path = [-5, 2, 2, 2, 2, 2, -5]
        decisions = study.policies(path, 1, 5, (4, 3, 2))
        self.assertTrue(all(not chosen for chosen, n in decisions.values()))
        for slots in ((4, 4, 2), (5, 3, 2), (4, 3, 1), (2, 3, 4)):
            with self.assertRaises(ValueError):
                study.policies(path, 1, 5, slots)

    def test_sparse_price_can_override_real_latest_normal(self):
        rows = study.empty()
        for history in ((-5, 1, 1, -1, 1), (0, 1, -5, 1, 1), (-5, 1, 1, 1, 1)):
            study.score(rows, (1, *history, 1), 0, 6, (5, 3, 1))
        self.assertEqual(
            (rows["eligible"], rows["outside"], rows["unknown"]), (1, 1, 1)
        )
        methods = rows["methods"]
        self.assertEqual(
            methods["quarter"],
            {"hit": 1, "outside": 1, "unknown": 1, "kept": 9, "missed": 0},
        )
        self.assertEqual(
            methods["latest_normal"],
            {"hit": 1, "outside": 0, "unknown": 1, "kept": 3, "missed": 0},
        )
        self.assertEqual(methods["tail_3"]["hit"], 0)
        self.assertEqual(methods["runs_2"]["hit"], 1)

    def test_an_early_regular_price_can_be_lost_after_many_discount_changes(self):
        path = (2, -10, 1, 2, 1, 2, 1, 2, 1, 2)
        result = study.policies(path, 0, 9, (7, 5, 2))
        self.assertFalse(result["runs_7"][0])
        self.assertTrue(result["latest_normal"][0])

    def test_corrupt_rollups_are_rejected(self):
        for damage in (
            lambda c: c.update(unknown=False),
            lambda c: c.update(support=0),
            lambda c: c["methods"].pop("all"),
            lambda c: c["methods"]["runs_1"].update(kept=0),
            lambda c: c["methods"]["latest_normal"].update(missed=1),
            lambda c: c["methods"]["tail_2"].update(outside=1),
        ):
            doc = json.loads(study.FILE.read_bytes())
            damage(doc["panels"]["summer"]["regions"]["us"]["same"])
            with self.assertRaises(ValueError):
                study.report(doc)

    def test_known_denominators_and_retained_counts(self):
        results = study.verify()
        self.assertEqual(
            tuple(results[panel]["both"]["support"] for panel in ("summer", "autumn")),
            (20338, 63662),
        )
        same, other, total = (results["all"][k] for k in ("same", "different", "both"))
        for cell, counts in (
            (same, (73156, 12350, 60782, 24)),
            (other, (10844, 7570, 3274, 0)),
            (total, (84000, 19920, 64056, 24)),
        ):
            self.assertEqual(
                tuple(cell[k] for k in ("support", "eligible", "outside", "unknown")),
                counts,
            )
            self.assertTrue(
                all(row["outside"] == 0 for row in cell["methods"].values())
            )
        for method, hits, kept in (
            ("tail_3", 2292, 252000),
            ("quarter", 12201, 252000),
            ("runs_3", 12343, 123428),
            ("all", 12350, 2427361),
            ("runs_all", 12350, 125880),
            ("latest_normal", 12350, 19950),
        ):
            self.assertEqual(same["methods"][method]["hit"], hits)
            self.assertEqual(total["methods"][method]["kept"], kept)
        self.assertEqual(total["methods"]["runs_3"]["missed"], 21)
        self.assertEqual(total["methods"]["latest_normal"]["unknown"], 24)

    def test_posthoc_last_gap_and_normal_for_any_registration(self):
        # A single forward pass is shared by all registration times. The seller does not
        # use a subscriber's private registration when updating either observation.
        for history in itertools.product((0, 1, 2, -1, -3), repeat=5):
            path = (1, *history, 2)
            last_normal = last_gap = -1
            for b, price in enumerate(path):
                if price == 0:
                    last_gap = b
                elif price < 0:
                    last_normal = b
                else:
                    for a in range(b):
                        if path[a] <= 0:
                            continue
                        if last_gap > a:
                            outcome = "unknown"
                        elif last_normal > a and -path[last_normal] > price:
                            outcome = "hit"
                        else:
                            outcome = "outside"
                        self.assertEqual(outcome, study.h.label(path, a, b))
