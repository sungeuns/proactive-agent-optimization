"""Independent small grouped-price comparators and aggregate integrity tests."""

import copy
import random
import unittest

from optional import catch_renew_firstknock_scale as model

sim = model.sim


class Replay(unittest.TestCase):
    def test_missed_and_recovered(self):
        # Two changes on the same slot defeat an XOR marker even if only one is watched.
        events = [
            (0, "interest", 1, 1, 0),
            (0, "interest", 2, 1, 0),
            (1, "down", 1, 0, 0),
            (1, "target", 1, 4, 6),
            (2, "up", 65, 0, 0),
            (3, "down", 2, 0, 0),
            (3, "target", 2, 6, 7),
        ]
        board = sim.replay(events, 2, 8, set())
        row = board["both"]
        self.assertEqual(row["priceReads"]["mod64"], [2, 2, 2])
        self.assertEqual(row["toggleMiss"], [1, 1])
        self.assertEqual(row["hits"], [[2, 2], [2, 2]])
        self.assertEqual(row["lostWhenSkipped"][1], [1, 0])
        self.assertEqual(row["lostWhenSkipped"][2], [1, 0])
        self.assertEqual(row["missIfIgnoringOverflow"]["1"], [1, 1])
        self.assertEqual(row["missIfIgnoringOverflow"]["4"], [0, 0])
        self.assertEqual(row["overwritten"][1], 1)
        self.assertEqual(board["down"]["toggleMiss"], [0, 0])

    def test_collision(self):
        board = sim.replay(
            [(0, "interest", 3, 1, 0), (0, "interest", 4, 1, 0), (1, "down", 67, 0, 0)],
            2,
            6,
            set(),
        )
        changes = board["both"]
        self.assertEqual(changes["priceReads"]["global"][0], 2)
        self.assertEqual(changes["priceReads"]["ids"][0], 0)
        self.assertEqual(changes["priceReads"]["mod64"][0], 1)
        self.assertEqual(changes["traffic"]["onlyOutside"], 1)

    def test_overflow_and_exact_link(self):
        events = [
            (0, "interest", 1, 1, 0),
            (0, "interest", 2, 1, 0),
            (0, "interest", 3, 1, 0),
            (1, "down", 1, 0, 0),
            (2, "down", 2, 0, 0),
        ]
        row = sim.replay(events, 2, 4, set())["down"]
        self.assertEqual(row["priceReads"]["k1"], [3, 1, 3])
        self.assertEqual(row["priceReads"]["k4"], [2, 1, 2])
        self.assertEqual(row["overflow"]["1"], [1, 3, 2])

    def test_end_and_exclusion(self):
        events = [
            (0, "interest", 1, 1, 0),
            (1, "down", 1, 0, 0),
            (1, "target", 1, 2, 3),
            (3, "down", 1, 0, 0),
            (3, "target", 1, 4, 4),
        ]
        row = sim.replay(events, 2, 4, set())["down"]
        self.assertEqual(row["hits"], [[0, 1], [0, 0]])
        self.assertEqual(row["opportunities"], 2)
        self.assertEqual(row["traffic"]["records"], 1)

    def test_registrations_cannot_emit_changes(self):
        events = [(0, "interest", 3, 1, 0), (2, "interest", 3, -1, 0)]
        board = sim.replay(events, 2, 4, set())
        self.assertEqual(board["full"], [1, 1, 1])
        self.assertFalse(board["both"]["traffic"])

    def test_truth_is_not_input_to_public_gate(self):
        events = [(0, "interest", 1, 1, 0), (1, "down", 1, 0, 0)]
        with_truth = sim.replay([*events, (1, "target", 1, 4, 5)], 1, 5, set())
        without = sim.replay(events, 1, 5, set())
        for key in ("traffic", "priceReads", "overflow"):
            self.assertEqual(with_truth["down"][key], without["down"][key])

    def test_compare_naive(self):
        chooser = random.Random(356)
        active = set()
        events = []
        expect = []
        for time in range(50):
            active.symmetric_difference_update(chooser.sample(range(1, 700), 19))
            pending = chooser.choices(range(1, 1100), k=chooser.randrange(0, 90))
            expect.append((active.copy(), pending))
        previous = set()
        for time, (watches, pending) in enumerate(expect):
            events.extend(
                (time, "interest", item, -1, 0) for item in previous - watches
            )
            events.extend((time, "interest", item, 1, 0) for item in watches - previous)
            events.extend((time, "down", item, 0, 0) for item in pending)
            previous = watches
        reads = sim.replay(events, 1, 50, set())["down"]["priceReads"]
        for policy, measured in reads.items():
            result = [0, 0, 0]
            for watches, pending in expect:
                if not pending:
                    continue
                if policy == "global" or (
                    policy.startswith("k") and len(pending) > int(policy[1:])
                ):
                    selected = watches
                elif policy == "ids" or policy.startswith("k"):
                    selected = watches.intersection(pending)
                elif policy == "mod64":
                    slots = {i % 64 for i in pending}
                    selected = {i for i in watches if i % 64 in slots}
                else:
                    width = int(policy[1:])
                    slots = {sim.key(i)[0] % width for i in pending}
                    selected = {i for i in watches if sim.key(i)[0] % width in slots}
                result[0] += len(selected)
                result[1] += (len(selected) + 99) // 100
                result[2] += len({sim.key(i)[1] for i in selected})
            self.assertEqual(result, measured, policy)


class Aggregate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = model.frozen()

    def test_exact_prices(self):
        v = self.doc["observations"]["300"]
        self.assertEqual(v["both"]["priceReads"]["mod64"][0], 9571271)
        self.assertEqual(v["down"]["priceReads"]["mod64"][0], 4797322)
        self.assertEqual(v["both"]["hits"][0], [97769, 104222])
        self.assertEqual(v["both"]["toggleMiss"], [36274, 38177])

    def test_costs(self):
        d = self.doc["model"]["300"]["both"]
        self.assertEqual(d["split"]["crossover"], [276, 26])
        p = d["pooled"]["byMethod"]
        self.assertEqual(
            p["global"]["allBytes"], 41760 * (32 + 28) + 853450 * 32 + 85151066 * 12
        )
        self.assertEqual(
            p["mod64"]["conditionalBytes"],
            41760 * 32 + 3914 * 516 + 97878 * 32 + 9571271 * 12,
        )
        self.assertEqual(p["repair1"]["productReads"], p["ids"]["productReads"])
        self.assertEqual(p["prices"]["priceRequests"], 0)

    def test_changed_measurement(self):
        for path in (
            ("observations", "300", "down", "hits", 0, 1),
            ("observations", "2024", "down", "priceReads", "ids", 0),
            ("model", "150", "both", "split", "byMethod", "global", "allBytes"),
        ):
            obj = copy.deepcopy(self.doc)
            v = obj
            for key in path[:-1]:
                v = v[key]
            v[path[-1]] += 1
            with self.assertRaises(ValueError):
                model.validate(obj)

    def test_unknown_source(self):
        data = copy.deepcopy(self.doc)
        data["input"]["cosmetics"] = "changed"
        with self.assertRaises(ValueError):
            model.validate(data)
