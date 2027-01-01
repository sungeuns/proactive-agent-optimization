"""Timing-only checkout replay. The scheduler cannot inspect true sale cutoffs."""

import json
import random
import unittest

from optional.woo import checkout_surge as lab


class Queue(unittest.TestCase):
    def test_wait_for_arrival_and_never_interrupt_assigned_work(self):
        # At time 7 one check has finished, the other is still running.
        arrivals = [3, 3, 5, 11, 5]
        due = [80, 80, None, 1, 20]
        self.assertEqual(
            lab.schedule(arrivals, due, [4, 6, 3, 7, 1], 2, "edf", 1),
            [7, 9, 16, 12, 10],
        )
        self.assertEqual(
            lab.schedule(arrivals, due, [4, 6, 3, 7, 1], 2, "fifo", 1),
            [7, 9, 10, 12, 16],
        )

    def test_cutoff_equality_and_skipping_do_not_charge_a_worker(self):
        due = [lab.MARGIN, lab.MARGIN + 1, None]
        replay = lab.schedule([0] * 3, due, [1, 5, 99], 1, "edf_expire", 2)
        self.assertEqual(replay, [None, 1, 6])
        self.assertEqual(lab.timely(replay, [0, lab.MARGIN + 1, lab.MARGIN + 5]), {1})
        # A pessimistic prior can incorrectly discard the fast second check.
        self.assertEqual(
            lab.schedule([0] * 3, due, [1, 5, 99], 1, "edf_guard", 2),
            [None, None, 1],
        )

    def test_matches_simple_dispatcher(self):
        rng = random.Random(3100)
        for _ in range(32):
            arrivals = [rng.randrange(20) for _ in range(16)]
            tags = [
                rng.choice([None, lab.MARGIN + rng.randrange(30)]) for _ in arrivals
            ]
            service = [rng.randrange(1, 8) for _ in arrivals]
            for policy in lab.POLICIES:
                slots = [0, 0, 0]
                pending = list(range(len(arrivals)))
                fifo = sorted(pending, key=arrivals.__getitem__)
                end = [None] * len(arrivals)
                costs = iter(service)
                while pending:
                    time = max(min(slots), min(arrivals[i] for i in pending))
                    slots = [max(time, free) for free in slots]
                    ready = [i for i in pending if arrivals[i] <= time]
                    ready.sort(key=arrivals.__getitem__)
                    if policy.startswith("edf"):
                        ready.sort(key=lambda i: tags[i] or float("inf"))
                    if policy == "tagged_slots":
                        original = fifo[len(fifo) - len(pending)]
                        if tags[original] is None:
                            ready = [original]
                        else:
                            ready = [i for i in ready if tags[i] is not None]
                            ready.sort(key=tags.__getitem__)
                    i = ready[0]
                    pending.remove(i)
                    if tags[i] is not None:
                        left = tags[i] - lab.MARGIN - time
                        if policy.endswith("guard") and left < 4:
                            continue
                        if policy.endswith("expire") and left <= 0:
                            continue
                    end[i] = slots[slots.index(time)] = time + next(costs)
                self.assertEqual(
                    lab.schedule(arrivals, tags, service, 3, policy, 4), end
                )


class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads(lab.SOURCE.read_bytes())
        cls.report = json.loads(lab.REPORT.read_bytes())

    def test_rebuild_and_check_measured_counts_independently(self):
        self.assertEqual(lab.run(self.source), self.report)
        row = self.source["trials"][0]["samples"][22]["estimate"]
        self.assertEqual(row["decision"], "recorded")
        for seconds, block in self.report["equal_windows"].items():
            cutoff = min(row["started_us"]) + int(seconds) * lab.SECOND - lab.MARGIN
            self.assertEqual(
                block["observed_with_margin"], sum(t <= cutoff for t in row["done_us"])
            )
            p = block["policies"]
            for suffix in ("", "_guard", "_expire"):
                self.assertEqual(p["fifo" + suffix], p["edf" + suffix])

    def test_paired_scoring_and_untagged_controls(self):
        for grid in self.report["mixed"].values():
            for kind in ("burst", "spread"):
                for order, group in grid[kind]["groups"].items():
                    for signal, row in group.items():
                        n = row["bursts"]
                        self.assertEqual(n, 32 if order == "shuffled" else 1)
                        fifo = row["policies"]["fifo"]
                        kept = row["policies"]["tagged_slots"]
                        self.assertEqual(fifo["calls"], 100 * n)
                        self.assertEqual(kept["untagged"], fifo["untagged"])
                        if signal in ("exact", "swapped"):
                            self.assertEqual(kept, row["policies"]["edf"])
                        if signal == "urgent_missing":
                            self.assertEqual(kept, fifo)
                        for scores in row["policies"].values():
                            self.assertLessEqual(scores["calls"], 100 * n)
                            self.assertLessEqual(scores["timely"], scores["calls"])
                            self.assertLessEqual(scores["urgent"], 50 * n)
                            self.assertLessEqual(scores["untagged"], scores["timely"])
                            self.assertEqual(
                                scores["timely"] - fifo["timely"],
                                scores["gained"] - scores["lost"],
                            )
                            if signal == "missing":
                                self.assertEqual(scores, fifo)
                            if signal == "urgent_missing":
                                self.assertEqual(scores["urgent"], scores["untagged"])

    def test_bad_timing_coverage_can_displace_timely_requests(self):
        group = self.report["mixed"]["2s_10s"]["burst"]["groups"]["shuffled"]
        exact = group["exact"]["policies"]
        self.assertGreater(exact["edf"]["timely"], exact["fifo"]["timely"])
        for signal in ("swapped", "urgent_missing"):
            p = group[signal]["policies"]
            self.assertLess(p["edf"]["timely"], p["fifo"]["timely"])
            self.assertGreater(p["edf"]["lost"], 0)

    def test_reject_incomplete_or_invalid_service_traces(self):
        with self.assertRaises(ValueError):
            lab.trace({"readers": 100, "workers": 6, "trials": [{"samples": []}]})
        row = self.source["trials"][0]["samples"][22]["estimate"]
        with self.assertRaises(ValueError):
            lab.service_order({**row, "done_us": row["started_us"]}, 90000)
        with self.assertRaises(ValueError):
            lab.service_order({**row, "done_us": row["done_us"][:-1]}, 90000)


if __name__ == "__main__":
    unittest.main()
