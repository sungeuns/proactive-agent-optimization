"""Use the archived raw triplets of cart completion, display and acknowledgement."""

import copy
import unittest
from fractions import Fraction

from optional import catch_renew_age as age


class AgeSensitivity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = age.read()
        cls.batches = age.groups(cls.doc)
        cls.report = age.study(cls.batches)
        cls.results = cls.report["results"]

    def test_paired_reconstruction_without_timeline_helper(self):
        observations = {m: [] for m in age.POLICIES}
        for shop in self.doc["main"]:
            for c in shop["cases"]:
                done = [r for r in c["lanes"] if "evidence" in r]
                base = c["steps"][3]["capture"]["t"]
                finished = [r["fresh"]["finish"] for r in done]
                for j, r in enumerate(done):
                    q = finished[j]
                    s = r["send"]
                    ack = r["done"]
                    observations["batch"].append((s - q, ack - base))
                    observations["reverse"].append((s - finished[-1 - j], ack - base))
                    observations["stream"].append(
                        (s - max(finished), ack - base - max(finished) + q)
                    )
                    observations["instant"].append((0, q - base + ack - s))
        for policy, data in observations.items():
            self.assertEqual(len(data), 66)
            for cap in age.AGES:
                self.assertEqual(
                    self.results[policy]["joint_done"][str(cap)],
                    [
                        sum(wait <= cap and delay < t for wait, delay in data)
                        for t in age.DEADLINES
                    ],
                )

    def test_freshness_gate(self):
        self.assertEqual((self.report["confirmed"], self.report["reentry"]), (66, 50))
        self.assertEqual(self.results["batch"]["lost_age"], [59, 58, 46, 31, 6, 2])
        self.assertEqual(self.results["reverse"]["lost_age"], [59, 56, 45, 31, 6, 2])
        self.assertEqual(self.results["batch"]["lost_reentry"], [44, 43, 32, 20, 0, 0])
        self.assertEqual(self.results["stream"]["lost_age"], [0] * 6)
        self.assertEqual(self.results["batch"]["age_ms"], [47, 892.5, 3276])
        self.assertEqual(self.results["stream"]["age_ms"], [37, 54, 81])
        self.assertEqual(
            self.results["stream_extra_ms"],
            {"0": 66, "25": 63, "50": 25, "75": 0, "100": 0},
        )

    def test_rank_swaps_change_identity(self):
        def selected(policy):
            return {
                (x.case, x.mode, x.zone)
                for x in age.timeline(self.batches, policy)
                if x.age <= 500
            }

        old, new = selected("batch"), selected("reverse")
        self.assertEqual((len(old), len(new), len(old & new)), (20, 21, 2))
        self.assertEqual(self.results["reverse"]["also_eligible_in_batch_500"], 2)
        self.assertEqual(self.results["batch"]["kept_500"]["csv"], 6)
        self.assertEqual(self.results["reverse"]["kept_500"]["csv"], 2)
        # Each lane visits every cart position exactly once in a full cycle.
        for mode, score in self.results["rotate_expected_500"].items():
            expected = sum(
                Fraction(sum(x.send - y.finish <= 500 for y in g), len(g))
                for g in self.batches
                for x in g
                if x.mode == mode
            )
            self.assertEqual(Fraction(score), expected)
            if mode in ("both", "text", "marked", "csv"):
                self.assertEqual(expected, Fraction(313, 80))

    def test_do_not_shorten_the_display(self):
        for group in self.batches:
            for method in age.POLICIES:
                changed = age.shifted(group, method)
                self.assertCountEqual(
                    [(x.begin, x.finish) for x in group],
                    [(x.begin, x.finish) for x in changed],
                )
                for a, b in zip(group, changed, strict=True):
                    self.assertEqual((a.case, a.mode, a.zone), (b.case, b.mode, b.zone))
                    self.assertEqual(
                        (a.done - a.send, a.first - a.send, a.sustained - a.first),
                        (b.done - b.send, b.first - b.send, b.sustained - b.first),
                    )
                    self.assertTrue(
                        b.finish <= b.send <= b.first <= b.sustained - 1000 < b.done
                    )
        for name, triple in [
            ("batch", (40, 10, 1)),
            ("reverse", (40, 10, 1)),
            ("stream", (47, 28, 21)),
            ("instant", (48, 30, 24)),
        ]:
            x = self.results[name]["deadlines"]["3000"]
            self.assertEqual((x["first"], x["sustained"], x["done"]), triple)

    def test_wall_clock_boundaries(self):
        e = self.batches[0][0]
        for metric in ("first", "sustained", "done"):
            t = getattr(e, metric)
            self.assertEqual(age.counts([e], t, e.age)[metric], 0)
            self.assertEqual(age.counts([e], t + 1, e.age)[metric], 1)
            self.assertEqual(age.counts([e], t + 1, e.age - 1)[metric], 0)
        with self.assertRaises(ValueError):
            age.shifted([e], "stream", overhead=-1)

    def test_actual_samples_and_exclusions(self):
        c = self.doc["main"][0]["cases"][0]
        r = next(x for x in c["lanes"] if "ack" in x)
        e = age.confirmed(c, r)
        ts = r["frames"][1][1]
        k = ts.index(e.sustained + c["steps"][3]["capture"]["t"])
        self.assertLess(ts[k - 1] - ts[0], 1000)
        self.assertGreaterEqual(ts[k] - ts[0], 1000)
        self.assertNotEqual(ts[k], ts[-1])
        for bad in ("gap", "stale", "meta", "order"):
            broken = copy.deepcopy(r)
            if bad == "gap":
                del broken["frames"][1][1][3:15]
            elif bad == "stale":
                broken["fresh"]["cart"][-1] += 1000
            elif bad == "meta":
                broken["evidence"][2] += 1
            else:
                broken["send"] = broken["fresh"]["finish"] - 1
            with self.assertRaises(ValueError):
                age.confirmed(c, broken)


if __name__ == "__main__":
    unittest.main()
