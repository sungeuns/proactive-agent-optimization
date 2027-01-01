"""Price, release, receipt and scheduling invariants for single-worker cart waves."""

import unittest
from itertools import permutations

from optional import catch_renew_burst as study


class TestBurst(unittest.TestCase):
    def test_record(self):
        data = study.verified()
        for key, totals in [("0", [66, 75, 96, 61]), ("60", [52, 56, 73])]:
            r = data[key]
            self.assertEqual(r["calls"], 104 * len(totals))
            self.assertEqual(
                list(map(sum, zip(*r["actual"].values(), strict=True))), totals
            )
        self.assertEqual(data["0"]["delay"]["60"]["shuffled"], [1585, 1841, 2333])
        self.assertEqual(data["0"]["delay"]["0"]["regular"], [66, 96, 96, 96])

    def test_stock_controls(self):
        for lag in (0, 60):
            rows = study.audit(study.read(lag), lag)
            for store in rows:
                for arm in store["stock"].values():
                    self.assertEqual((arm["held"], arm["out"]), (2, 2))
                    self.assertGreaterEqual(min(arm["duration"]), lag * study.MS)
                    self.assertTrue(set(arm["wins"]).isdisjoint(range(4)))

    def test_receipt_boundaries(self):
        jobs = [(0, 150, "63122", "OW-A")]
        self.assertEqual(study.replay(jobs, [149], "fifo"), [0])
        self.assertEqual(study.replay(jobs, [150], "fifo"), [])
        self.assertEqual(study.ceiling(jobs, [150]), 0)

    def test_no_lookahead(self):
        announcements = [200 * study.MS, 150 * study.MS, 80 * study.MS]

        def pick(now):
            return study.choose({0, 1, 2}, [0, 1, 5], now, announcements, "edf")

        self.assertEqual(pick(0), (0, False))
        self.assertEqual(pick(1), (1, False))
        self.assertEqual(pick(5), (2, False))
        self.assertEqual(pick(35 * study.MS), (1, False))
        self.assertEqual(pick(155 * study.MS), (0, True))

    def test_oracle(self):
        for first in (1, 2, 3):
            jobs = [
                (0, 5, "63122", "OW-D"),
                (1, 3, "04524", "OW-B"),
                (2, 6, "04524", "OW-A"),
                (4, 7, "63122", "OW-E"),
            ]

            def objective(indices, costs, jobs=jobs):
                end = count = 0
                for i in indices:
                    end = max(end, jobs[i][0]) + costs[i]
                    count += int(end < jobs[i][1])
                return count

            for costs in permutations((first, 1, 2, 4)):
                expected = max(
                    objective(order, costs) for order in permutations(range(4))
                )
                self.assertEqual(study.ceiling(jobs, costs), expected)

    def test_changed_measurement(self):
        for key, value in [
            ("begin", -1),
            ("index", 1),
            ("diagnostic", True),
            ("select", False),
        ]:
            doc = study.read()
            doc[0]["waves"][0]["work"][0][key] = value
            with self.assertRaises(ValueError):
                study.audit(doc)

    def test_wrong_metadata(self):
        doc = study.read()
        doc[0]["waves"][2]["requests"][0]["hint"] += 1
        with self.assertRaisesRegex(ValueError, "metadata"):
            study.audit(doc)

    def test_wrong_total(self):
        doc = study.read()
        doc[0]["waves"][0]["work"][0]["row"]["bill"]["total"] += 1
        with self.assertRaisesRegex(ValueError, "cart mismatch"):
            study.audit(doc)

    def test_wait_required(self):
        doc = study.read(60)
        doc[0]["waves"][0]["work"][0]["row"]["trace"][0][6] = 1
        with self.assertRaisesRegex(ValueError, "delay"):
            study.audit(doc, 60)
