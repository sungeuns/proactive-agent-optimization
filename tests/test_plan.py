import json
import unittest
from collections import Counter
from itertools import product

from pilot.plan import ARMS, INTENTS, SCREENS, plan, template, unique_object


class PlanTests(unittest.TestCase):
    def test_complete_factorials_and_disabled_defaults(self):
        for stage, slots, reps in [("pilot", 1, 1), ("expanded", 5, 5)]:
            study = plan(stage, 42)
            cases = study["cases"]
            expected = set(
                product(
                    [f"P{i + 1:02d}" for i in range(slots)],
                    ARMS[stage],
                    INTENTS,
                    range(1, reps + 1),
                )
            )
            actual = Counter(
                (c["platform"], c["arm"], c["intent"], c["repeat"]) for c in cases
            )
            self.assertEqual(actual, Counter(expected))
            self.assertEqual(len(cases), 9 if stage == "pilot" else 375)
            self.assertEqual(study["case_count"], len(cases))
            self.assertEqual(len(study["screening"]), slots * len(ARMS[stage]) * 3)
            rows = cases + study["screening"]
            self.assertEqual(len({c["run_id"] for c in rows}), len(rows))
            self.assertTrue(all(not c["enabled"] for c in rows))
            self.assertTrue(all("evidence_status" not in c for c in rows))

    def test_seed_and_balanced_positions(self):
        for stage in ARMS:
            study = plan(stage, 20261225)
            cases = study["cases"]
            self.assertEqual(study, plan(stage, 20261225))
            self.assertNotEqual(cases, plan(stage, 42)["cases"])
            n = len(ARMS[stage])
            counts = Counter()
            for offset in range(0, len(cases), n):
                block = cases[offset : offset + n]
                self.assertEqual(len({row["pair_id"] for row in block}), 1)
                self.assertEqual(sorted(row["arm"] for row in block), list(ARMS[stage]))
                for index, row in enumerate(block):
                    group = row["intent"] if stage == "expanded" else "all"
                    counts[row["platform"], group, row["arm"], index] += 1
            self.assertEqual(set(counts.values()), {1})

    def test_screen_before_activation_and_stop_on_failure(self):
        gates = template("pilot", 42)
        slot = gates["slots"]["P01"]
        slot["arms"]["B"]["support_confirmed"] = True
        slot["benchmark_permitted"] = True
        self.assertFalse(
            any(r["enabled"] for r in plan("pilot", 42, gates)["screening"])
        )
        slot["participant_opt_in"] = True
        screened = plan("pilot", 42, gates)
        self.assertEqual(
            [s["control"] for s in screened["screening"] if s["enabled"]], list(SCREENS)
        )
        self.assertEqual(screened["enabled_cases"], 0)
        slot["arms"]["B"].update(dict.fromkeys(SCREENS, "passed"))
        allowed = plan("pilot", 42, gates)
        self.assertEqual(allowed["enabled_cases"], 3)
        self.assertTrue(
            all(c["enabled"] == (c["arm"] == "B") for c in allowed["cases"])
        )
        self.assertEqual(
            [c["run_id"] for c in allowed["cases"]],
            [c["run_id"] for c in screened["cases"]],
        )
        slot["arms"]["A"]["revoked"] = "failed"
        self.assertEqual(plan("pilot", 42, gates)["enabled_cases"], 0)

    def test_expansion_requires_review_and_per_slot_eligibility(self):
        gates = template("expanded", 42)
        slot = gates["slots"]["P03"]
        slot.update(benchmark_permitted=True, participant_opt_in=True)
        for a in slot["arms"].values():
            a.update(support_confirmed=True, **dict.fromkeys(SCREENS, "passed"))
        self.assertEqual(plan("expanded", 42, gates)["enabled_cases"], 0)
        gates["pilot_reviewed"] = True
        self.assertEqual(plan("expanded", 42, gates)["enabled_cases"], 75)

    def test_reject_partial_or_ambiguous_gates(self):
        for bad in [None, "yes", 1, "false"]:
            gates = template("pilot", 42)
            gates["slots"]["P01"]["participant_opt_in"] = bad
            with self.assertRaises(ValueError):
                plan("pilot", 42, gates)
        with self.assertRaises(ValueError):
            plan("pilot", 42, template("pilot", 43))
        with self.assertRaises(ValueError):
            plan("pilot", 42, template("expanded", 42))
        with self.assertRaises(ValueError):
            json.loads('{"P01":false,"P01":true}', object_pairs_hook=unique_object)
