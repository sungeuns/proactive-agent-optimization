"""Check learned layout isolation, exposure costs and pinned aggregates."""

import itertools
import json
import unittest
from datetime import UTC, datetime, timedelta

from optional import catch_pool_layout as study


def line(day, invoice, code, price=10):
    return (
        invoice,
        code,
        1,
        datetime(2011, 7, 4, tzinfo=UTC) + timedelta(days=day),
        price,
        "United Kingdom",
    )


class Learned(unittest.TestCase):
    def test_future_never_affects_training(self):
        old = [line(-8, "a", "11111"), line(-8, "a", "22222"), line(-10, "b", "11111")]
        other = [line(-7, "a2", "22222"), line(2, "x", "33333")]
        masks = study.scan(old)[4]
        self.assertEqual(masks, study.scan(old + other)[4])
        self.assertEqual(set(masks), {"11111", "22222"})
        self.assertEqual(study.fit(masks), study.fit(study.scan(other + old)[4]))

    def test_anchor_support_and_fallback(self):
        names = list("abcd")
        masks = {"a": 15, "b": 51, "c": 7, "d": 16}
        self.assertEqual(study.anchor(names, masks, 2), list("acbd"))
        masks["c"] = 3
        self.assertEqual(study.anchor(names, masks, 2), names)

    def test_pair_swap_reduces_incidence(self):
        names = list("abcd")
        masks = {"a": 15, "b": 240, "c": 15, "d": 240}
        result, n = study.swap(names, masks, 2)
        self.assertEqual(n, 1)
        self.assertEqual(study.visits(result, masks, 2), 8)
        self.assertEqual(study.visits(names, masks, 2), 16)
        self.assertCountEqual(result, names)

    def test_overlap_union(self):
        masks = {"a": 3, "b": 6, "c": 1}
        self.assertEqual(study.except_one(["a", "b", "c"], masks), (7, [7, 3, 7]))

    def test_exhaustive_single_exchange(self):
        keys = list("abcd")
        for masks in itertools.product(range(1, 5), repeat=4):
            sets = dict(zip(keys, masks, strict=True))
            values = []
            for a, b in [(0, 0), *itertools.product((0, 1), (2, 3))]:
                trial = keys.copy()
                trial[a], trial[b] = trial[b], trial[a]
                values.append(
                    sum(
                        any(sets[trial[x + j]] & (1 << i) for j in range(2))
                        for i in range(3)
                        for x in (0, 2)
                    )
                )
            result, _ = study.swap(keys, sets, width=2, steps=1)
            self.assertEqual(study.visits(result, sets, 2), min(values))

    def test_append_keeps_positions(self):
        rows = [
            line(-12, "z", "00004"),
            line(-5, "q", "00002"),
            line(-5, "q", "00001"),
            line(-1, "t", "00003"),
            line(0, "u", "00005"),
        ]
        _, prior, groups, days, masks, _ = study.scan(rows)
        keys, _ = study.fit(masks)
        study.selected(0, groups, days, prior, keys)
        for current in keys.values():
            self.assertEqual(current, ["00004", "00001", "00002", "00003"])

    def test_bucket_rate_consistency(self):
        orders = [line(-6, str(k), "00001") for k in range(400)]
        _, prior, groups, days, masks, _ = study.scan(orders)
        keys, _ = study.fit(masks)
        _, folds, groups = study.selected(0, groups, days, prior, keys)
        self.assertEqual(len(folds), 100)
        self.assertEqual(len(groups["all"]), sum(map(len, folds)))
        self.assertEqual(len(groups["tenth"]), sum(map(len, folds[:10])))
        self.assertEqual(groups["hundredth"], folds[0])

    def test_stored_exposure_costs(self):
        data = json.loads(study.FILE.read_bytes())
        aggregate = study.verify(data)
        self.assertEqual(data["training"]["invoices"], 8551)
        self.assertEqual(data["training"]["moves"], 133)
        for field, counts in (
            ("local", [83128, 81412, 80959]),
            ("active", [781] * 3),
            ("hits", [17749, 16579, 17474]),
            ("catalog", [77074] * 3),
        ):
            self.assertEqual(
                [aggregate["all"][k][field] for k in study.METHODS], counts
            )
        for k in study.METHODS:
            for w in data["history"]:
                self.assertLessEqual(w["all"][k]["active"], w["all"][k]["groups"])
                self.assertEqual(w["all"][k]["catalog"], w["head"][k]["catalog"])

    def test_fold_counts_and_overhead(self):
        tables = json.loads(study.FILE.read_bytes())["folds"]
        self.assertEqual(
            [sum(values) for values in zip(*tables, strict=True)],
            [8206, 44427, 44161, 43607],
        )
        self.assertEqual(sum(v[3] < v[1] for v in tables), 96)
        for v in tables:
            self.assertGreater(min(v[1:]), v[0])

    def test_tamper_detection(self):
        data = json.loads(study.FILE.read_bytes())
        data["history"][0]["all"]["anchor"]["catalog"] += 1
        with self.assertRaises(ValueError):
            study.verify(data)
        data = json.loads(study.FILE.read_bytes())
        data["folds"][2][2] += 1
        with self.assertRaises(ValueError):
            study.verify(data)

    def test_per_order_pair_tally(self):
        layouts = {
            "popular": study.hist.layout([1, 2, 3, 4], 2),
            "anchor": study.hist.layout([1, 3, 2, 4], 2),
            "swap": study.hist.layout([1, 4, 3, 2], 2),
        }
        orders = [{1: 1, 2: 0}, {1: 2, 3: 3}, {1: 1, 4: 1}, {1: 0, 4: 3}]
        stats = study.compare(orders, layouts, set())
        self.assertEqual(stats["pairs"]["anchor"], [1, 2, 1])
        self.assertEqual(stats["pairs"]["swap"], [2, 1, 1])

    def test_early_skus_not_reused_across_pages(self):
        masks = {s: ((s % 23) + 1) for s in range(207)}
        keys, _ = study.fit(masks)
        for layout in keys.values():
            self.assertCountEqual(layout, masks.keys())
            groups, count = study.hist.layout(layout, 100)
            self.assertEqual(count, {0: 100, 1: 100, 2: 7})
            self.assertEqual(len(groups), 207)
