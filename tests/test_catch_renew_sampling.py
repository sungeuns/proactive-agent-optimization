"""Direct independent phase enumeration and observed-data guards for Clerk replay."""

import json
import unittest

from optional import catch_renew_sampling as s


def direct(start, end, targets, costs, order, period):
    """Enumerate ticks, skip occupied workers and check each job in wall time."""
    x, y = costs
    if order == "first":
        visits = [(0, 0, x), (1, x.service, y)]
    elif order == "reverse":
        visits = [(1, 0, y), (0, y.service, x)]
    else:
        visits = [(0, 0, x), (1, 0, y)]
    stats = {m: [0, 0, 0, 0, 0] for m in ("whole", "read", "point")}
    total = 0
    for phase in range(period):
        free = start
        found = {key: set() for key in stats}
        for tick in range(start + phase, end, period):
            if free > tick:
                continue
            total += 1
            for zone, offset, cost in visits:
                begin = tick + offset
                read = begin + cost.observed
                finish = begin + cost.service
                free = max(free, finish)
                for idx, w in enumerate(targets):
                    if zone != w.zone or finish > w.due:
                        continue
                    if begin >= w.begin and finish <= w.safe:
                        found["whole"].add(idx)
                    if read >= w.begin and finish <= w.safe:
                        found["read"].add(idx)
                    if w.begin <= read < w.next_edit:
                        found["point"].add(idx)
        for key, arr in stats.items():
            for i in found[key]:
                arr[i] += 1
            arr[3] += int(len(found[key]) == 3)
            arr[4] += bool(found[key])
    return stats, total


class Sampling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = s.load()
        cls.targets = s.slots(cls.frames)
        cls.pr = s.profiles(cls.frames)
        cls.doc = s.verify()

    def test_reference_tick_simulation(self):
        start = self.frames[0]["zones"][-1]["guest"]["finish"]
        stop = self.frames[-1]["edit"]["at"]
        for order in s.ORDERS:
            for at, p in ((0, 1000), (1, 1500), (7, 1750), (2, 5000)):
                costs = self.pr[at]
                observed, rounds = direct(start, stop, self.targets, costs, order, p)
                model = s.poll(
                    start, stop, self.targets, costs, order, p, tuple(observed)
                )
                self.assertEqual(rounds, model["rounds"])
                for m, counts in observed.items():
                    self.assertEqual(counts, model[m])

    def test_edges_and_duration(self):
        self.assertEqual(
            s.edges(self.frames),
            {"whole": (1033, 1183), "read": (1798, 1827), "point": (2061, 2061)},
        )
        w = s.Slot(3, 0, 10, 18, 20, 25)
        job = s.Call(6, 8)
        self.assertEqual(s.bounds(w, job, "whole"), (10, 10))
        self.assertEqual(s.bounds(w, job, "read"), (4, 10))
        self.assertEqual(s.bounds(w, job, "point"), (4, 13))
        self.assertEqual(s.phase_mask(0, 10, 10, 10, 9, 10), 512)
        self.assertEqual(s.phase_mask(0, 10, 10, 10, 10, 11), 0)
        self.assertEqual(s.phase_mask(0, 10, 10, 10, 7, 6), 0)
        with self.assertRaises(ValueError):
            s.phase_mask(1, 3, 2, 3, 1, 2)

    def test_held_is_not_an_offer(self):
        holds = {(5, 0), (5, 1), (6, 0), (6, 1)}
        self.assertFalse(s.decide(self.frames, holds))
        self.assertEqual(s.decide(self.frames, holds, True), [(7, 0), (7, 1)])
        self.assertEqual(s.decide(self.frames, {(3, 0)} | holds), [(4, 0)])
        self.assertEqual(
            s.decide(self.frames, {(3, 0), (8, 0), (8, 1)}), [(4, 0), (9, 0), (9, 1)]
        )

    def test_sequence_gap_and_no_record(self):
        for removed in ((3,), (8,), (3, 8)):
            anonymous = s.history(self.frames, removed, False)
            numbered = s.history(self.frames, removed, True)
            self.assertNotIn("incomplete", [x[2] for x in anonymous])
            self.assertIn("incomplete", [x[2] for x in numbered])
            a = [x for x in anonymous if x[2] == "ask"]
            b = [x for x in numbered if x[2] == "ask"]
            self.assertEqual(a, b)
            self.assertEqual(len(a), 3 - int(3 in removed) - 2 * int(8 in removed))
        self.assertEqual(s.history(self.frames, (3,), True)[0], [4, 0, "incomplete"])
        self.assertEqual(s.history(self.frames, (3,), False)[0], [4, 0, "skip"])
        self.assertEqual(s.history(self.frames, (), True)[0], [4, 0, "ask"])

    def test_lag_is_not_a_historical_quote(self):
        def lag(rev, ms):
            return s.signals(
                self.frames, self.targets, self.pr, "up", delayed=(rev,), delay=ms
            )["whole"]

        self.assertEqual(lag(3, 1187), [1, 1, 1])
        self.assertEqual(lag(3, 1188), [0, 1, 1])
        self.assertEqual(lag(8, 411), [1, 1, 1])
        self.assertEqual(lag(8, 412), [1, 1, 0])
        self.assertEqual(lag(8, 2100), [1, 0, 0])
        self.assertEqual(
            s.signals(self.frames, self.targets, self.pr, "price")["whole"], [0, 1, 1]
        )

    def test_recovery_poll_all_integer_delays(self):
        window = (
            self.frames[7]["zones"][-1]["guest"]["finish"]
            - self.frames[7]["edit"]["at"]
        )
        for row in self.doc["queue"]:
            p = row["period"]
            success = sum(
                min(p, window - a.service - b.service + 1) for a, b in self.pr
            )
            self.assertEqual(row["scores"]["read"]["three"], success)
            self.assertEqual(row["scores"]["whole"]["three"], success)
            self.assertEqual(
                row["scores"]["whole"]["at_risk"], [0, 0, 12 * p - success]
            )
            self.assertEqual(row["calls"], 19)
            self.assertEqual(row["queue_checks"], 12 * 21252)

    def test_corruption(self):
        raw = json.loads(s.SOURCE.read_bytes())["raw"]
        raw["frames"][4]["zones"][1]["guest"]["cart"] = [201, 96000, 4001, 100001]
        with self.assertRaises(ValueError):
            s.validate_source(raw)
        doc = json.loads(s.OUT.read_bytes())
        doc["read_poll"]["first"][0]["read"]["miss"] += 1
        with self.assertRaises(ValueError):
            s.validate(doc)


if __name__ == "__main__":
    unittest.main()
