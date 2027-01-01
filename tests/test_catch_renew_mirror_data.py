import json
import unittest
from itertools import product

from optional import catch_renew_mirror_data as lab


class MirrorHistory(unittest.TestCase):
    def test_price_at_signup_is_the_absolute_cap(self):
        def scan(times, values, updates=None):
            if updates is None:
                updates = times
            return lab.day_pair((updates, times, values), 0)

        self.assertEqual(
            scan([-1, 4, 8, 100], [100, 120, 100, 99]), ("equal", 4, 8, 100)
        )
        self.assertEqual(
            scan([-1, 0, 4, 8], [90, 100, 110, 99]), ("below", 4, 8, lab.DAY)
        )
        self.assertEqual(scan([-1, 1, 2, 3], [100, 110, 109, 99]), ())
        self.assertEqual(scan([-1, 1, 2, 3], [100, 99, 120, 99]), ())
        self.assertEqual(scan([-1, 1, 2, 3], [100, 120, 0, 99]), ())
        self.assertEqual(scan([-1, 1, lab.DAY], [100, 120, 99]), ())
        self.assertEqual(
            scan([-1, 1, 2, lab.DAY + 1], [100, 120, 99, 0]), ("below", 1, 2, lab.DAY)
        )
        self.assertIsNone(scan([1, 2, 3], [100, 120, 99]))
        self.assertIsNone(scan([-1, 1, 2], [0, 120, 99]))
        self.assertIsNone(
            scan([-1, 1, 2], [100, 120, 99], [-lab.archive.price.WEEK - 1])
        )
        self.assertEqual(
            scan([-1, 1, 2], [100, 120, 99], [-lab.archive.price.WEEK]),
            ("below", 1, 2, lab.DAY),
        )

    def test_per_second_schedule_by_enumeration(self):
        # Price updates exactly on a tick are read at the following poll.
        for rise, duration, span in product(
            (1, 59, 60, 61, 3600),
            (1, 59, 60, 61, 119, 120, 299, 300, 1799, 1800, 3599, 3600),
            (1, 11, 12, 60, 70, 71, 150),
        ):
            back = rise + duration
            end = back + span
            stats = lab.score(rise, back, end)
            histories = []
            help_count = {k: [] for k in lab.GAPS}
            for phase in range(lab.PERIOD):
                reads = range(phase, back + lab.PERIOD + 1, lab.PERIOD)
                found = reads[-1] + lab.CHECK < end
                self.assertGreater(reads[-1], back)
                histories.append(found)
                for k in lab.GAPS:
                    seen = any(rise < t <= back for t in reads[: -(k + 1)])
                    help_count[k].append(found and not seen)
            self.assertEqual(stats["history"], histories[0])
            self.assertEqual(stats["historyPhases"], sum(histories))
            for k, outcomes in help_count.items():
                self.assertEqual(stats[f"extra{k}"], outcomes[0])
                self.assertEqual(stats[f"extraPhases{k}"], sum(outcomes))

    def test_deadline_and_ineligible_timelines(self):
        self.assertEqual(lab.score(1, 2, 70)["history"], 0)
        self.assertEqual(lab.score(1, 2, 71)["extra0"], 1)
        self.assertEqual(lab.score(1, 60, 131)["extra0"], 0)
        self.assertEqual(lab.score(60, 61, 131)["extra0"], 1)
        for times in [(0, 1, 10), (1, 1, 3), (2, 1, 3), (1, 2, 2), (1, 2, lab.DAY + 1)]:
            with self.assertRaises(ValueError):
                lab.score(*times)

    def test_frozen_results(self):
        raw = lab.OUT.read_bytes()
        self.assertEqual(lab.digest(raw), lab.PIN)
        data = json.loads(raw)
        lab.validate(data)
        self.assertEqual(data["total"]["registrations"], 7070168)
        groups = data["total"]["groups"]
        self.assertEqual(groups["equal"]["pairs"], 6120)
        self.assertEqual(groups["below"]["pairs"], 4288)
        equal, below = groups["equal"], groups["below"]
        self.assertEqual((equal["history"], equal["extra0"]), (6111, 71))
        self.assertEqual(below["history"], 4187)
        self.assertEqual(
            [below[f"extra{k}"] for k in lab.GAPS], [44, 129, 214, 283, 429, 612]
        )
        self.assertEqual(below["extraPhases0"], 2445)
        self.assertEqual(groups["all"]["extraPhases0"], 6457)
        counts = groups["all"]
        self.assertEqual(counts["history"], 10298)
        self.assertEqual(
            [counts[f"extra{k}"] for k in lab.GAPS], [115, 433, 805, 1042, 1472, 1933]
        )
        counts["extra0"] += 1
        with self.assertRaises(ValueError):
            lab.validate(data)

    def test_impossible_annual_results_rejected_after_reaggregation(self):
        for field in ("history", "extra0", "extraPhases0", "heldLT60"):
            data = json.loads(lab.OUT.read_bytes())
            data["years"]["2024"]["groups"]["below"][field] = 10**8
            data["total"] = lab.combine(data["years"])
            with self.assertRaises(ValueError):
                lab.validate(data)
