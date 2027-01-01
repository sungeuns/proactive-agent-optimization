import json
import unittest
from itertools import product
from pathlib import Path

from tools import pool_cost as cost

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/pool"


def load(name="dense"):
    return json.loads((EXAMPLES / (name + ".json")).read_bytes())


def data(agents, distinct, batch):
    group = {"copies": 1, "distinct": distinct, "agents": agents}
    return {
        "batch": batch,
        "groups": [group],
        "setup": 0,
        "private": 0,
        "retry": 0,
        "extra": 0,
    }


class PoolCost(unittest.TestCase):
    def test_examples(self):
        for name, watches, baseline, ideal, proposed in [
            ("dense", 200000, 201550, 1750, 2000),
            ("private", 200000, 226050, 26250, 26500),
            ("split", 200000, 201550, 21550, 21800),
            ("mixed", 496, 340, 116, 356),
        ]:
            row = cost.compare(load(name))
            self.assertEqual(row["watches"], watches)
            self.assertEqual(row["baseline"], baseline)
            self.assertEqual(row["ideal"], ideal)
            self.assertEqual(row["proposed"], proposed)
            self.assertEqual(row["saved"], baseline - proposed)
            for k in (10, 100):
                self.assertEqual(row["targets"][str(k)]["met"], name == "dense")
        self.assertEqual(
            cost.compare(load())["targets"]["100"],
            {"met": True, "extra_margin": 15, "max_private": 515},
        )
        self.assertIsNone(cost.compare(load("split"))["targets"]["10"]["max_private"])

    def test_period_counts(self):
        root = EXAMPLES.parents[1] / "results"
        for file, store, totals in [
            ("pool-interest.json", "cosmetics", (24154, 3225, "7.48", "69.61")),
            ("pool-interest-pages.json", "november", (20390, 5478, "3.72", "6.98")),
        ]:
            sample = json.loads((root / file).read_bytes())[store]["cases"][
                "return-10-14"
            ]
            values = {
                "watches": sample["watches"],
                "direct_public": sample["agent"],
                "shared_public": sample["batch"],
                "setup": sample["enrolled"],
                "private": sample["hit"],
                "retry": 0,
                "extra": 0,
            }
            row = cost.compare(values)
            self.assertEqual((row["baseline"], row["proposed"]), totals[:2])
            self.assertEqual(row["factor"]["overall"], totals[2])
            unregistered = cost.compare(values | {"setup": 0})
            self.assertEqual(unregistered["factor"]["overall"], totals[3])
            for patch in [
                {"groups": []},
                {"watches": True},
                {"direct_public": values["watches"] + 1},
                {"shared_public": values["direct_public"] + 1},
                {"shared_public": 0},
            ]:
                with self.assertRaises(ValueError):
                    cost.compare(values | patch)
        self.assertEqual(cost.factor(1, 101), "<0.01")
        self.assertEqual(cost.factor(19999, 200), "99.99")

    def test_small_explicit_sets(self):
        # Two agents, arbitrary overlap. Page through actual sets without ceil().
        for a, b, shift, size in product(
            range(1, 7), range(1, 7), range(6), range(1, 9)
        ):
            left = set(range(a))
            right = set(range(shift, shift + b))
            merged = left | right
            counts = [{"count": 1, "items": x} for x in (a, b)]
            row = cost.compare(data(counts, len(merged), size))
            self.assertEqual(row["watches"], a + b)
            self.assertEqual(
                row["baseline"],
                sum(len(list(options)[::size]) for options in (left, right)),
            )
            self.assertEqual(row["proposed"], len(list(merged)[::size]))
            self.assertGreaterEqual(row["saved"], 0)

    def test_exact_targets_and_breakpoints(self):
        for k in (10, 100):
            for n, common, extra, private in product(
                (k - 1, k, k + 1, 3 * k, 10 * k), range(3), range(4), (0, 1, 15)
            ):
                record = data([{"count": n, "items": 1}], 1, 1)
                record.update(setup=common, extra=extra, private=private)
                t = cost.compare(record)["targets"][str(k)]
                candidates = [
                    p
                    for p in range(50)
                    if n + common + p >= k * (1 + common + p + extra)
                ]
                self.assertEqual(t["max_private"], max(candidates, default=None))
                self.assertEqual(t["met"], private in candidates)
                old = n + common + private
                boundary = 1 + common + private + extra + t["extra_margin"]
                self.assertLessEqual(boundary * k, old)
                self.assertGreater((boundary + 1) * k, old)

    def test_no_cross_group_batches(self):
        record = data([{"count": 100, "items": 1}], 1, 1000)
        record["groups"][0]["copies"] = 100
        record["groups"].append(
            {"copies": 1, "distinct": 1, "agents": [{"count": 1, "items": 1}]}
        )
        row = cost.compare(record)
        self.assertEqual(row["direct_public"], 10001)
        self.assertEqual(row["shared_public"], 101)
        self.assertFalse(row["targets"]["100"]["met"])

    def test_shape_and_range_guards(self):
        record = load()
        group = record["groups"][0]
        bucket = group["agents"][0]
        for bad in [
            None,
            [],
            record | {"buyer": 1},
            record | {"batch": True},
            record | {"groups": []},
            record | {"groups": [group] * 101},
            record | {"setup": 0.1},
            record | {"extra": -1},
            record | {"private": "1"},
            record | {"retry": 1_000_000_000},
            *(
                record | {"groups": [group | patch]}
                for patch in [
                    {"copies": 0},
                    {"store": 42},
                    {"distinct": 1001},
                    {"agents": [bucket] * 101},
                    {"agents": []},
                    {"agents": [bucket | {"user": 7}]},
                    {"agents": [bucket | {"items": 2}]},
                    {"agents": [bucket | {"count": False}]},
                ]
            ),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cost.compare(bad)
        with self.assertRaises(ValueError):
            cost.unique([("retry", 3), ("retry", 1)])
        group["copies"] = 10_000_000
        self.assertEqual(cost.compare(record)["watches"], 10_000_000_000)
        group["copies"] += 1
        with self.assertRaises(ValueError):
            cost.compare(record)
