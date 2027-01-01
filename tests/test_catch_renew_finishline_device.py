"""Content, position, queueing and time tests with no live desktop or service."""

import json
import unittest

from optional import catch_renew_finishline_device as device


class DisplayEvidence(unittest.TestCase):
    @staticmethod
    def frames(rows, step=100, start=100, finish=1200):
        return [(t, rows) for t in range(start, finish + 1, step)]

    def test_archive(self):
        result = device.verified()
        for mode, doc in result.items():
            self.assertEqual(set(doc["totals"]), set(device.METHODS))
            for record in doc["totals"].values():
                self.assertEqual(record["eligible"], 246)
                self.assertLessEqual(record["cleared"], record["anchored"])
                self.assertEqual(record["send"] - record["replaced"], record["close"])
            if mode == "parallel":
                self.assertTrue(all(d["eligible"] == 30 for d in doc["extra"].values()))
        self.assertEqual(result["shared"]["clip"], list(range(13)))

        base = result["parallel"]["totals"]
        tight = result["parallel"]["extra"]
        self.assertEqual(
            [base[m]["anchored"] for m in device.METHODS], [27, 162, 228, 228, 228]
        )
        self.assertEqual(
            [base[m]["cleared"] for m in device.METHODS], [27, 161, 228, 228, 216]
        )
        self.assertEqual(
            [base[m]["send"] for m in device.METHODS], [27, 168, 63, 63, 234]
        )
        self.assertEqual(
            [tight[m]["anchored"] for m in device.METHODS], [3, 3, 3, 30, 3]
        )
        self.assertEqual(
            [tight[m]["content"] for m in device.METHODS], [3, 12, 28, 30, 27]
        )
        self.assertTrue(
            all(
                not (d["stale"] or d["wrong"] or d["duplicates"])
                for d in [*base.values(), *tight.values()]
            )
        )

    def test_spurious_match(self):
        frames = self.frames([(0, 43)])
        correct = device.inspect_series("burst", frames)
        self.assertEqual(correct["anchored"], 1)
        self.assertEqual(correct["cleared"], 0)
        self.assertEqual(
            device.inspect_series("burst", [*frames, (1250, [])])["cleared"], 1
        )
        for key in (12, 25, -1, 24):
            got = device.inspect_series("burst", self.frames([(key, 43)]))
            self.assertEqual(got["anchored"], 0)
        self.assertTrue(
            device.inspect_series(
                "burst", self.frames([(0, 43)], start=1900, finish=2400)
            )["wrong"]
        )

    def test_moved_row(self):
        frames = self.frames([(0, 43)], finish=600) + self.frames([(0, 76)], start=700)
        seen = device.inspect_series("burst", frames)
        self.assertEqual((seen["anchored"], seen["content"]), (0, 1))
        samples = [(t, 43) for t in range(0, 1001, 100)]
        self.assertEqual(device.lengths(samples, True), [1000])
        samples.pop(5)
        self.assertEqual(device.lengths(samples, True), [400, 400])

    def test_duplicate_intervals(self):
        first = self.frames([(0, 43)], finish=1100)
        frames = first + [(1200, [])] + self.frames([(0, 43)], start=1300, finish=2400)
        dupe = device.inspect_series("long", frames)
        self.assertEqual((dupe["anchored"], dupe["extra_runs"]), (0, 1))
        renew = first + [(1200, [])] + self.frames([(0, 43)], start=1800, finish=2900)
        self.assertEqual(device.inspect_series("again", renew)["anchored"], 2)

    def test_cancellation(self):
        for policy in ("compact", "fixed"):
            p = device.Dispatch("revoke", policy)
            self.assertEqual(p.step(100)[1], [[-1, list(range(12))]])
            self.assertEqual(p.step(230)[1], [])
            sent = p.step(550)[1][0][1]
            self.assertNotIn(1, sent)
            self.assertNotIn(5, sent)
            self.assertEqual(sent.count(24), 2 if policy == "fixed" else 0)
            self.assertEqual(p.step(700)[1], [])
            self.assertEqual(p.step(1800)[1], [[-1, []]])
        seen = device.inspect_series("revoke", [(550, [(1, 12)]), (651, [(5, 88)])])
        self.assertEqual((seen["eligible"], seen["stale"]), (10, 1))

    def test_late_rejected(self):
        d = device.Dispatch("late", "fixed")
        self.assertEqual(d.step(100)[1], [[-1, list(range(6))]])
        self.assertEqual(d.step(1150)[1], [])
        self.assertEqual(d.step(1300)[1], [])
        self.assertEqual(d.step(1800)[1], [[-1, []]])

    def test_invalid_evidence(self):
        doc = json.loads(device.OUT.read_bytes())
        doc["groups"][0]["lanes"][0]["events"][0][2][0][1] = [7]
        with self.assertRaises(ValueError):
            device.audit(doc)
        controls = doc["calibration"]["controls"]
        controls[12][0][0][2] = controls[0][0][0][2]
        with self.assertRaises(ValueError):
            device.reference(doc)
