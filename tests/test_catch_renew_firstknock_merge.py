"""Check loss recovery, timing and queue accounting independently on small signals."""

import copy
import unittest

from optional import catch_renew_firstknock_merge as study

lab = study.lab


class Pulses(unittest.TestCase):
    def test_schedule_boundary(self):
        series = [1, 1, 5, 6, 8]
        self.assertEqual(
            lab.frames(series, "grid1", 12), [(1, 2), (5, 3), (6, 4), (8, 5)]
        )
        self.assertEqual(lab.frames(series, "grid5", 12), [(5, 3), (10, 5)])
        self.assertEqual(lab.frames(series, "grid5", 10), [(5, 3)])
        self.assertEqual(
            lab.frames(series, "instant", 12),
            list(zip(series, range(1, 6), strict=True)),
        )

    def test_leading(self):
        self.assertEqual(
            lab.frames([1, 1, 2, 31, 35, 65, 110], "leading30", 120),
            [(1, 1), (31, 4), (61, 5), (91, 6)],
        )
        self.assertEqual(
            lab.frames([1, 2, 80], "leading30", 100), [(1, 1), (31, 2), (80, 3)]
        )

    def test_receipt(self):
        events = [
            (0, "interest", 1, 1, 0),
            (0, "interest", 2, 1, 0),
            (1, "down", 1, 0, 0),
            (1, "target", 1, 3, 5),
            (3, "up", 2, 0, 0),
        ]
        schedules, data = lab.prepare(events, 8)
        r = lab.evaluate(lab.timeline(schedules["instant"], []), data, 0)
        self.assertEqual(r["hits"], [[0, 1], [0, 1], [0, 0]])
        self.assertEqual((r["itemReads"], r["priceCalls"]), (2, 1))
        self.assertEqual((r["omitted"], r["unseen"]), (1, 0))

    def test_unseen(self):
        events = [
            (0, "interest", 1, 1, 0),
            (1, "down", 1, 0, 0),
            (1, "target", 1, 151, 180),
        ]
        runs = lab.experiments(events, 200)
        x = runs["instant"]["only"]["skips"][0]
        y = runs["instant"]["check"]["skips"][0]
        self.assertEqual(x["unseen"], 1)
        self.assertEqual(y["unseen"], 0)
        self.assertEqual(y["hits"], [[1, 1], [0, 1], [0, 1]])
        self.assertEqual(runs["instant"]["check"]["clean"]["itemReads"], 1)
        self.assertEqual(runs["instant"]["check"]["clean"]["duplicate"], 1)

    def test_slow_queue(self):
        events = [(0, "interest", i * 64 + 1, 1, 0) for i in range(101)]
        events += [(1, "down", 1, 0, 0), (1, "target", 1, 3, 4)]
        row = lab.experiments(events, 5)["instant"]["only"]["clean"]
        self.assertEqual(row["priceCalls"], 2)
        self.assertEqual(row["queue"]["1"], [2, 0, 1])
        self.assertEqual(row["queue"]["4"], [1, 1, 1])

    def test_simultaneous(self):
        events = [(0, "interest", 1, 1, 0), (1, "down", 1, 0, 0), (1, "up", 65, 0, 0)]
        runs = lab.experiments(events, 5)
        self.assertEqual(runs["instant"]["only"]["clean"]["priceCalls"], 2)
        self.assertEqual(runs["grid1"]["only"]["clean"]["priceCalls"], 1)

    def test_periodic_during_wait(self):
        events = [
            (0, "interest", 1, 1, 0),
            (145, "down", 1, 0, 0),
            (145, "target", 1, 155, 181),
        ]
        row = lab.experiments(events, 200)["grid60"]
        self.assertEqual(row["only"]["clean"]["hits"][0], [0, 1])
        self.assertEqual(row["check"]["clean"]["hits"][0], [1, 1])
        self.assertEqual(row["check"]["clean"]["duplicate"], 1)


class Backlog(unittest.TestCase):
    def test_in_progress_is_not_pending(self):
        rows = [(0, "interest", 1, 1, 0), (1, "down", 1, 0, 0), (1, "up", 65, 0, 0)]
        out = study.pending.replay(rows, "instant", 10)["rates"]["1"]
        self.assertEqual(out["held"], 0)
        self.assertEqual(out["itemReads"], 2)
        self.assertEqual(out["maxWait"], 2)

    def test_first_position(self):
        # Three batches are required. Only the second and third remain pending at time one.
        rows = [(0, "interest", 1 + 64 * i, 1, 0) for i in range(201)]
        final = 1 + 64 * 200
        rows.extend(
            [(1, "up", 1, 0, 0), (1, "down", final, 0, 0), (1, "target", final, 5, 6)]
        )
        out = study.pending.replay(rows, "instant", 10)["rates"]["1"]
        self.assertEqual(out["held"], 101)
        self.assertEqual(out["maxWait"], 4)
        self.assertEqual(out["fifo"], [0, 0])
        self.assertEqual(out["merged"], [1, 1])

    def test_delayed_benefit(self):
        rows = [(0, "interest", 1 + 64 * i, 1, 0) for i in range(201)]
        final = 1 + 64 * 200
        rows.extend(
            [(1, "up", 1, 0, 0), (2, "down", final, 0, 0), (2, "target", final, 4, 5)]
        )
        one = study.pending.replay(rows, "instant", 10)["rates"]["1"]
        self.assertEqual(one["held"], 1)
        self.assertEqual(one["merged"], [0, 1])


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.frozen()

    def test_complete(self):
        q = self.doc["runs"]
        self.assertEqual(q["instant"]["only"]["clean"]["hits"][1], [98556, 104516])
        self.assertEqual(
            q["instant"]["only"]["clean"]["queue"]["1"], [7053, 97293, 103522]
        )
        self.assertEqual(
            q["poll150"]["check"]["clean"]["queue"]["1"], [312, 98105, 104190]
        )

    def test_altered(self):
        for path in (
            ("instant", "only", "clean", "hits", 0, 1),
            ("grid5", "check", "skips", 0, "scans"),
            ("poll300", "check", "clean", "priceCalls"),
        ):
            doc = copy.deepcopy(self.doc)
            pos = doc["runs"]
            for k in path[:-1]:
                pos = pos[k]
            pos[path[-1]] += 1
            with self.assertRaises(ValueError):
                study.validate(doc)
