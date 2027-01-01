"""Cross-check the offline sample replay from raw WooCommerce cart archives."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import chain, combinations, pairwise

from optional import gauge_scope as lab

PIN = "b99c735c112428fc34e4edab3ecbe5b2df9c360b3b18927c7af7ea2c2354a105"


class GaugeScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.OUT.read_bytes())

    def test_frozen_artifact_and_replay(self):
        self.assertEqual(hashlib.sha256(lab.OUT.read_bytes()).hexdigest(), PIN)
        self.assertEqual(self.data, lab.build())
        self.assertEqual(len(self.data["inputs"]), 4)

    def test_independent_adjacent_counts_from_raw_totals(self):
        for name in ("sameBand", "sameUnit"):
            counts = Counter()
            for data in ("patrol-store", "stamp-store", "rung-store"):
                for store in lab.base.source(data)["stores"]:
                    for a, b in pairwise(store["carts"]):
                        for code in ("04524", "63122"):
                            n = changes = 0
                            for x, y in zip(a[code], b[code], strict=True):
                                self.assertEqual(x[0], y[0])
                                if x[1] is None or x[1] != y[1]:
                                    continue
                                prev, now = int(x[2]), int(y[2])
                                if (
                                    name == "sameBand"
                                    and (prev - 1) // 500 != (now - 1) // 500
                                ):
                                    continue
                                n += 1
                                changes += prev != now
                                counts["entries"] += prev > 10000 >= now
                            counts.update(
                                blocks=1,
                                affected=int(changes > 0),
                                singles=int(changes == 1),
                                candidates=n,
                                changes=changes,
                                empty=int(n == 0),
                            )
            panel = self.data[name]
            self.assertEqual(counts, {k: panel[k] for k in counts})

    def test_equal_budget_and_partition_invariance(self):
        blocks = [lab.compare(a, b, True) for a, b in lab.histories()] + lab.sparse()
        for old, _, _ in blocks:
            for k in (1, 2, 4, len(old)):
                k = min(k, len(old))
                for policy in lab.POLICIES:
                    groups = lab.groups(old, policy, k)
                    self.assertEqual(groups, lab.groups(old[::-1], policy, k))
                    self.assertEqual(len({g[0].sku for g in groups}), k)
                    if not policy.startswith("fixed-"):
                        self.assertCountEqual(chain.from_iterable(groups), old)

    def test_budget_is_charged_before_followup(self):
        for key in ("sameBand", "sameUnit", "sparse"):
            panel = self.data[key]
            for row in panel["budgets"].values():
                probes = row["probes"]
                for r in row["policies"].values():
                    self.assertLessEqual(r["triggers"], panel["affected"])
                    self.assertLessEqual(r["singleHits"], panel["singles"])
                    self.assertLessEqual(r["probeChanges"], probes)
                    self.assertLessEqual(
                        r["blockFound"] - r["probeChanges"], r["blockExtra"]
                    )
                    self.assertLessEqual(r["blockExtra"] + probes, panel["candidates"])
                    if "groupFound" in r:
                        self.assertLessEqual(r["groupExtra"], r["blockExtra"])
                        self.assertLessEqual(r["groupFound"], r["blockFound"])
                        self.assertLessEqual(r["groupEntries"], r["blockEntries"])
                        self.assertLessEqual(
                            r["groupFound"] - r["probeChanges"], r["groupExtra"]
                        )
                    if probes == panel["candidates"]:
                        self.assertEqual(r["probeChanges"], panel["changes"])
                        self.assertEqual(r["blockEntries"], panel["entries"])
                        self.assertEqual(r["triggers"], panel["affected"])

    def test_uniform_against_enumerated_probes(self):
        total = Counter()
        for a, b in lab.histories():
            old, changed, entered = lab.compare(a, b, False)
            probes = list(combinations(old, min(2, len(old))))
            for sample in probes:
                hits = len(changed.intersection(x.sku for x in sample))
                if hits:
                    w = 1 / len(probes)
                    total.update(
                        triggers=w,
                        singleHits=w * (len(changed) == 1),
                        probeChanges=w * hits,
                        probeEntries=w
                        * len(entered.intersection(x.sku for x in sample)),
                        blockEntries=w * len(entered),
                        blockExtra=w * (len(old) - len(sample)),
                        blockFound=w * len(changed),
                    )
        expected = self.data["sameUnit"]["budgets"]["2"]["uniformExpectation"]
        self.assertEqual(expected, {k: round(v, 6) for k, v in total.items()})

    def test_equal_total_budget_and_no_singleton_advantage(self):
        for panel in [self.data[k] for k in ("sameBand", "sameUnit", "sparse")] + [
            self.data["synthetic"][k] for k in ("singleEdit", "unchanged")
        ]:
            full = panel["budgets"]["4"]
            for policy, runs in panel["postHocFour"].items():
                self.assertEqual(
                    runs["direct"]["changes"], full["policies"][policy]["probeChanges"]
                )
                for r in runs.values():
                    self.assertEqual(r["carts"], full["probes"])
                    self.assertLessEqual(r["entries"], r["changes"])
                    if panel["changes"] == panel["singles"]:
                        self.assertEqual(r["changes"], runs["direct"]["changes"])

    def test_second_stage_only_uses_first_probe_evidence(self):
        rows = tuple(lab.Item(f"X{i}", 9700, 301, i >= 4) for i in range(8))
        groups = lab.groups(rows, "class-first", 2)
        self.assertEqual(lab.follow_up(groups, set(), 2), {"X1", "X5"})
        self.assertEqual(lab.follow_up(groups, {"X4"}, 2), {"X5", "X6"})
        self.assertEqual(lab.follow_up(groups, {"X1", "X2"}, 2), {"X1", "X5"})
        self.assertEqual(lab.follow_up(groups, {"X0", "X4"}, 2), {"X1", "X5"})

    def test_observed_singleton_missed_despite_known_previous_class(self):
        old, now = list(lab.histories())[118]
        block = lab.compare(old, now, False)
        self.assertEqual(block.entered, {"X37"})
        self.assertEqual(block.changed, {"X37"})
        self.assertNotIn("X39", {x.sku for x in block.previous})
        self.assertEqual(
            [g[0].sku for g in lab.groups(block.previous, "classFee-last", 2)],
            ["X41", "X40"],
        )
        self.assertEqual(lab.score([block], 2, "classFee-last")["triggers"], 0)
        self.assertFalse(lab.compare(old, now, True).changed)

    def test_injections_are_singletons_and_never_false_positives(self):
        controls = self.data["synthetic"]
        self.assertEqual(controls["skipped"], 0)
        p = controls["singleEdit"]
        self.assertEqual(p["blocks"], 1392)
        self.assertEqual(p["singles"], p["blocks"])
        for k, hit in zip(("1", "2", "4", "8"), (216, 430, 840, 1392), strict=True):
            for r in p["budgets"][k]["policies"].values():
                self.assertEqual(r["singleHits"], hit)
                self.assertEqual(r["blockFound"], hit)
            for r in controls["unchanged"]["budgets"][k]["policies"].values():
                self.assertFalse(any(r.values()))

    def test_snapshot_restrictions_and_threshold_boundary(self):
        old = {
            "a": lab.Item("a", 9700, 300, False),
            "b": lab.Item("b", 9700, 301, True),
        }
        new = {
            "a": lab.Item("a", 9700, 301, True),
            "b": lab.Item("b", 9700, 300, False),
        }
        self.assertFalse(lab.compare(old, new, True).previous)
        block = lab.compare(old, new, False)
        self.assertEqual(block.previous, tuple(old.values()))
        self.assertEqual(block.entered, {"b"})
        self.assertFalse(lab.compare(old, {"a": None, "b": None}, False).previous)
        edge = lab.Item("x", 10000, 0, True)
        self.assertEqual(
            lab.controls([lab.Block((edge,), frozenset(), frozenset())])["skipped"], 1
        )
