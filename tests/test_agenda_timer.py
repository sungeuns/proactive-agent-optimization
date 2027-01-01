"""Regression checks over isolated MV3 captures. No browser or network is started."""

import copy
import json
import unittest
from collections import Counter

from optional import agenda_timer as timer


class Alarms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads(timer.REPORT.read_bytes())
        cls.evidence = timer.validate(data)
        cls.trials = {(r["name"], r["round"]): r for r in data["rows"]}

    def test_edited_population(self):
        plan = timer.windows(0)
        self.assertEqual(set(plan), {i for i in range(600) if i % 6})
        self.assertEqual(
            Counter(s for s, _ in plan.values()), {0: 300, 1200: 100, 2400: 100}
        )
        self.assertEqual(
            Counter(e - s for s, e in plan.values()), {500: 250, 5000: 250}
        )
        self.assertEqual((plan[1][0], plan[4][0]), (1200, 0))

    def test_existing_alarm_rejected_at_capacity(self):
        rec = self.trials["stay", 0]["arms"]["patch"]
        self.assertEqual(rec["before"]["remaining"], 500)
        self.assertEqual(len(rec["before"]["rejected"]), 100)
        self.assertEqual(len(rec["after"]["rejected"]), 200)
        self.assertEqual(
            len(set(rec["after"]["rejected"]) - set(rec["before"]["rejected"])), 167
        )
        self.assertEqual(rec["after"]["remaining"], 416)
        self.assertEqual(len(rec["after"]["cleared"]), 84)

    def test_cost_of_silent_replacement_failure(self):
        for rep in (0, 1):
            stay = self.evidence["stay", rep]
            patch = stay["patch"]
            self.assertEqual(
                (patch["hit"], patch["early"], patch["expired"]), (290, 84, 42)
            )
            for policy, count in (("bucket", 3), ("rebuild", 500)):
                self.assertEqual(stay[policy]["calls"], count)
                self.assertEqual(stay[policy]["hit"], 500)

    def test_missing_or_unauthorized_names_fail_validation(self):
        row = copy.deepcopy(self.trials["stay", 0])
        callback = next(e for e in row["arms"]["patch"]["events"] if e[2] == "fire")
        callback[4] = "i0"  # revoked
        with self.assertRaises(ValueError):
            timer.score(row, "patch")
        callback[4] = "i501"  # not registered
        with self.assertRaises(ValueError):
            timer.score(row, "patch")

    def test_exclusive_deadline_and_late_dispatch(self):
        row = copy.deepcopy(self.trials["stay", 0])
        wave = next(
            e
            for e in row["arms"]["bucket"]["events"]
            if e[2] == "fire" and e[4] == "b0"
        )
        for delta, expired, early in (
            (-1, 0, 300),
            (0, 0, 0),
            (499, 0, 0),
            (500, 150, 0),
        ):
            wave[3] = row["t"] + delta
            result = timer.score(row, "bucket")
            self.assertEqual((result["expired"], result["early"]), (expired, early))

    def test_worker_shutdown_and_restart_are_different(self):
        for rep in (0, 1):
            before = self.evidence["before", rep]
            stopped = self.evidence["stop", rep]
            self.assertEqual(stopped["memory"]["calls"], 0)
            self.assertEqual(stopped["bucket"]["calls"], 3)
            self.assertGreater(stopped["bucket"]["boot"], 1)
            self.assertEqual(before["bucket"]["calls"], 0)
            self.assertEqual(before["startup"]["startup"], 0)
            self.assertEqual(before["init"]["installs"], 2)
            self.assertEqual(before["init"]["calls"], 3)

    def test_longer_lead_control(self):
        long = self.evidence["long", 0]
        self.assertEqual(long["memory"]["calls"], 0)
        self.assertEqual(long["bucket"]["calls"], 3)
        self.assertEqual(long["rebuild"]["calls"], 500)
        self.assertEqual(long["patch"]["calls"], 416)

    def test_alarm_list_was_empty_on_early_relaunch(self):
        for rep in (0, 1):
            events = self.trials["before", rep]["arms"]["init"]["events"]
            check = [event for event in events if event[2] == "repair" and event[0] > 0]
            self.assertEqual(len(check), 1)
            self.assertEqual(check[0][-1], 0)
            self.assertLess(check[0][3], self.trials["before", rep]["t"])

    def test_double_wake_guard(self):
        for rep in (0, 1):
            events = self.evidence["twice", rep]
            self.assertGreater(events["recover"]["again"], 0)
            self.assertGreater(events["claim"]["blocked"], 0)
            self.assertEqual(events["claim"]["again"], 0)
            self.assertEqual(events["claim"]["calls"], 3)
            self.assertEqual(events["init"]["again"], 0)

    def test_return_after_all_short_windows(self):
        for rep in (0, 1):
            for policy in ("recover", "init", "claim"):
                self.assertEqual(self.evidence["over", rep][policy]["hit"], 0)
                mid = self.evidence["mid", rep][policy]
                self.assertEqual(mid["long"], 250)
                self.assertLessEqual(mid["short"], 100)
                late = self.evidence["late", rep][policy]
                self.assertEqual(late["long"], 250)
                self.assertLessEqual(late["short"], 50)

    def test_corrupt_capture_fails_closed(self):
        row = copy.deepcopy(self.trials["stay", 0])
        row["arms"]["bucket"]["events"].append(row["arms"]["bucket"]["events"][-1])
        with self.assertRaises(ValueError):
            timer.score(row, "bucket")
        rec = row["arms"]["patch"]
        rec["after"]["rejected"].pop()
        with self.assertRaises(ValueError):
            timer.installation("patch", rec)


class Spread(unittest.TestCase):
    def test_registered_limit_and_short_windows(self):
        stats = timer.spread_scores(json.loads(timer.SPREAD.read_bytes()))
        for cohort in stats.values():
            self.assertEqual(cohort["q1"]["calls"], 500)
            self.assertEqual(cohort["q100"]["calls"], 31)
            self.assertEqual(cohort["q1000"]["calls"], 4)
            for m, record in cohort.items():
                self.assertLess(record["short"], record["long"])
                self.assertEqual(record["long"], 500 if m == "q1" else 600)

    def test_overlaps_in_catchup_rejected(self):
        data = json.loads(timer.SPREAD.read_bytes())
        data["rows"][1]["arms"]["q0"]["receipts"][1][1] = 0
        with self.assertRaises(ValueError):
            timer.spread_scores(data)


if __name__ == "__main__":
    unittest.main()
