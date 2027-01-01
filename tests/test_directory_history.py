"""Independent fixtures for discovery, pointer accounting and frozen evidence."""

import json
import unittest
from copy import deepcopy

from optional import directory_history as lab


class DirectoryHistory(unittest.TestCase):
    def test_public_revisions_include_unobserved_and_unregistered_items(self):
        old = {1: {1: 100, 2: 100}, 2: {1: 100}, 3: {1: 100}, 4: {1: 100}}
        now = {1: {1: 100, 2: 99}, 3: {1: 101}, 4: {1: 100}, 5: {1: 10}}
        self.assertEqual(lab.hints(old, now), {"changed": {1, 2, 3, 5}, "down": {1}})

    def test_first_observation_and_gap_never_credited_twice(self):
        enrolled = {1: {1: 100, 2: 100, 3: 100, 4: 100}, 2: {5: 100}}
        slots = [
            enrolled,
            enrolled,
            {1: {1: 90, 2: 91}, 2: {5: 90}, 3: {6: 1}},
            {1: {1: 80, 2: 90, 3: 89}, 2: {5: 95}},
            {1: {1: 60, 2: 90, 3: 85}, 2: {5: 80}},
        ]
        panel = lab.evaluate(slots, 2)
        lab.verify_panel(panel)
        p = panel["population"]
        self.assertEqual((p["watches"], p["sellers"], p["all_sellers"]), (5, 2, 3))
        self.assertEqual((p["events"], p["gaps"], p["unseen"]), (3, 1, 1))
        self.assertEqual(panel["signals"]["changed"]["gap_covered"], 1)
        self.assertEqual(panel["signals"]["down"]["gap_covered"], 1)
        for arm in panel["budgets"]["10"]["arms"].values():
            self.assertEqual(arm["reads"], [3] * 4)
        self.assertEqual(panel["budgets"]["10"]["arms"]["down.fill"]["hits"], [0] * 4)

    def test_gap_alone_does_not_signal_decline(self):
        panel = lab.evaluate([{1: {1: 100}}, {}, {1: {1: 80}}, {1: {1: 60}}], 2)
        lab.verify_panel(panel)
        self.assertEqual(panel["population"]["registration_slot_zero_based"], 0)
        self.assertEqual(panel["population"]["events"], 0)
        self.assertEqual(panel["signals"]["changed"]["gap_covered"], 1)
        self.assertEqual(panel["signals"]["down"]["gap_covered"], 0)

    def test_pick_cost_delay_noise_outage_and_spare_reads(self):
        rank = {k: [1, 2, 3, 4] for k in lab.BASELINES}
        current = {"changed": {3, 4}, "down": {4}}
        prior = {"changed": {2}, "down": {2}}
        picks = lab.pick(
            rank, current, prior, {"noise10": {2}, "noise50": {1, 2}}, True, 3
        )
        self.assertEqual(picks["history"], {1, 2, 3})
        self.assertEqual(picks["changed.fill"], {3, 4})
        self.assertEqual(picks["down.only"], {4})
        self.assertEqual(picks["down.fill"], {1, 4})
        self.assertEqual(picks["down.noise10"], {2, 4})
        self.assertEqual(picks["down.noise50"], {1, 2})
        self.assertEqual(picks["changed.outage"], {1, 2})
        self.assertEqual(picks["changed.late"], {1, 2})
        self.assertEqual(lab.prioritize([1, 2], {2}, 1, True), set())

    def test_scores_end_at_enrollment(self):
        before = {1: {1: 200}, 2: {1: 100}}
        at = {1: {1: 100}, 2: {1: 100}}
        slots = iter([before, at, {2: {1: 80}}])
        _, _, score, *_ = lab.training(slots, 2)
        self.assertEqual(next(slots), {2: {1: 80}})
        self.assertGreater(score[1], score[2])

    def test_unselected_price_cannot_close_a_watch(self):
        reader = lab.ActiveReader({1: {1: 100}, 2: {2: 200}}, {1: 1, 2: 0.5})
        self.assertEqual(reader.select([1, 2], 1), {1})
        reader.observe({1}, {1: {1}, 2: {2}})
        self.assertEqual(reader.select([1, 2], 1), {2})
        self.assertEqual(reader.pending, {1: set(), 2: {2}})
        self.assertEqual(reader.select([1, 2], 2, {1, 2}, {1}), {1})
        self.assertEqual(reader.select([1, 2], 1, {1, 2}, {1}), set())

    def test_target_differs_from_public_flag(self):
        prior = {s: {1: 100} for s in range(20)}
        now = deepcopy(prior)
        now[0][1] = 95
        now[1][1] = 90
        report = lab.explore([prior, prior, now], 2)
        self.assertEqual(report["large_updates"], 1)
        for t, known, large in (("5", 2, 1), ("10", 1, 1), ("20", 0, 0)):
            row = report["targets"][t]
            self.assertEqual((row["events"], row["large_events"]), (known, large))
            self.assertEqual(row["arms"]["large"]["hits"], [large] * 4)
            self.assertEqual(row["arms"]["large"]["reads"], [2] * 4)

    def test_replay_labels_reconcile_and_aggregates_are_pinned(self):
        data = json.loads(lab.REPORT.read_bytes())
        lab.validate(data)
        for name, total, history, revision, down, large in (
            ("appliances", 128, 45, 62, 81, 112),
            ("daily", 12954, 2347, 2326, 2411, 2527),
        ):
            p = data[name]
            self.assertEqual(p["population"]["events"], total)
            rows = p["budgets"]["10"]["arms"]
            self.assertEqual(rows["history"]["hits"], [history] * 4)
            self.assertEqual(rows["changed.fill"]["hits"], [revision] * 4)
            self.assertEqual(rows["down.fill"]["hits"], [down] * 4)
            active = data["exploratory"][name]["targets"]["10"]["arms"]
            self.assertEqual(active["large"]["hits"], [large] * 4)
        data["exploratory"]["appliances"]["targets"]["10"]["arms"]["direct"]["hits"][
            1
        ] += 1
        with self.assertRaises(ValueError):
            lab.validate(data)
        panel = data["daily"]
        panel["budgets"]["5"]["arms"]["down.outage"]["reads"][0] -= 1
        with self.assertRaises(ValueError):
            lab.verify_panel(panel)


if __name__ == "__main__":
    unittest.main()
