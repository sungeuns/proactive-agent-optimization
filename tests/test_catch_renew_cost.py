"""Cache sharing never overrides a later private registration or a more recent gap."""

import itertools
import json
import unittest
from copy import deepcopy

from optional import catch_renew_cost as study


class Decisions(unittest.TestCase):
    def test_each_cutoff_and_every_five_step_path(self):
        for observations in itertools.product((0, 1, -1, -2), repeat=5):
            values = [1, *observations, 1]
            queries = [(a, 6, [(1, 1)]) for a in (0, 3, 2, 1, 4, 5)]
            expected = []
            for a, _, _ in queries:
                previous = next((v for v in reversed(values[a + 1 : 6]) if v <= 0), 0)
                expected.append([1] if previous == -2 else [])
            for method in study.METHODS:
                actual, _ = study.select({1: values}, queries, [6], method)
                self.assertEqual(actual, expected)

    def test_separate_products_endpoints_and_ties(self):
        panel = {k: [7, -10, 6, 0, 6] for k in (22, 2, 1, 4, 5, 20, 12)}
        panel[20][3] = -10
        groups = {(0, r): [[k for k in panel if k % 8 == r]] for r in range(8)}
        pairs = [(0, 2, None), (0, 4, None)]
        ordered = study.prepare(panel, pairs, groups, 1)
        want = [
            [k for _, k in prices if b == 2 or k == 20][:4] for a, b, prices in ordered
        ]
        for method in study.METHODS:
            self.assertEqual(study.select(panel, ordered, [2, 4], method)[0], want)
        many = [(0, 2, sorted((6, k) for k in panel))]
        for method in study.METHODS:
            self.assertEqual(study.select(panel, many, [2], method)[0], [[1, 2, 4, 5]])

    def test_earlier_sampling_cannot_see_future_price(self):
        panel = {k: [100 if k % 9 else 0, 5, 1] for k in range(1024)}
        pairs = [(0, 2, None)]
        groups = study.lists(panel, pairs)
        for v in panel.values():
            v[1:] = [-50, 0]
        self.assertEqual(groups, study.lists(panel, pairs))
        for (a, region), watches in groups.items():
            for watch in watches:
                self.assertEqual(len(set(watch)), 100)
                self.assertTrue(all(k % 8 == region and panel[k][a] > 0 for k in watch))


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.stats = study.verify()

    def test_both_catalogs_and_repeated_agent_counts(self):
        for name, expect in (
            ("summer", (29134, 34, 8339)),
            ("autumn", (8029, 0, 53292)),
        ):
            group = self.doc["archives"][name]
            c = group["cells"]["100"]["counts"]
            self.assertEqual((c["chosen"], c["unknown"], c["cached"]), expect)
            self.assertEqual(c["lists"], 12000)
            self.assertEqual(c["registered"], 400000)
            for n, stats in self.stats[name]["times_ns"].items():
                rows = group["cells"][n]["samples"]
                self.assertEqual(len(rows), 6)
                for m in study.METHODS:
                    for pos, mode in enumerate(("elapsed", "cpu")):
                        values = sorted(
                            row["filter"][pos] + row[m][pos] for row in rows
                        )
                        self.assertEqual(
                            stats[mode][m],
                            [values[0], (values[2] + values[3]) / 2, values[-1]],
                        )

    def test_bad_trials_and_changed_decisions_are_rejected(self):
        for edit in (
            lambda v: v["counts"].update(rank_digest="e" * 64),
            lambda v: v["counts"].update(cached=99999999),
            lambda v: v["counts"].update(unknown=4),
            lambda v: v["samples"].pop(),
            lambda v: v["samples"][0].update(build=[10**15, 10**15]),
            lambda v: v["samples"][1].update(lazy=[0, 0]),
            lambda v: v["samples"][2].update(scan=[False, 1234]),
            lambda v: v["samples"][3].pop("filter"),
        ):
            doc = deepcopy(self.doc)
            edit(doc["archives"]["summer"]["cells"]["1"])
            with self.assertRaises(ValueError):
                study.compare(self.doc, doc)

    def test_replay_permits_machine_speed_to_change(self):
        fresh = json.loads(study.FILE.read_bytes())
        fresh["archives"]["summer"]["cells"]["1"]["samples"][0]["scan"] = [12, 10]
        self.assertNotEqual(self.stats, study.compare(self.doc, fresh))


class CurrentPrices(unittest.TestCase):
    def test_mapping_drops_regular_and_missing_keeps_current_ties(self):
        from optional import catch_renew_order as order

        panel = {
            k: [9, -15, val] for k, val in enumerate((0, -6, 4, 4, 0, -8, 10, 3, 10))
        }
        groups = {(0, r): [[k for k in panel if k % 8 == r]] for r in range(8)}
        pairs = [(0, 2, None)]
        self.assertEqual(
            order.mapped(panel, pairs, groups, 1, [2]),
            study.prepare(panel, pairs, groups, 1),
        )
        self.assertEqual(
            order.execute(panel, pairs, groups, 1, [2], "paths"),
            order.execute(panel, pairs, groups, 1, [2], "map"),
        )

    def test_posthoc_traces_link_to_same_decisions(self):
        from optional import catch_renew_order as order

        self.assertEqual(set(order.verify()), set(study.h.PANEL))
        doc = json.loads(order.FILE.read_bytes())
        cell = doc["archives"]["summer"]["cells"]["1"]
        cell["counts"]["chosen"] += 1
        with self.assertRaises(ValueError):
            order.report(doc)
        cell["counts"]["chosen"] -= 1
        cell["trials"][0]["map"][0] = True
        with self.assertRaises(ValueError):
            order.report(doc)
