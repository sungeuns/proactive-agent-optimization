"""The rolling slot can be borrowed once. No price or user ID enters the scheduler."""

import copy
import itertools
import unittest

from optional import catch_renew_lead as study
from tools.offerwatch_renew_reserve import reserve


class Schedule(unittest.TestCase):
    def test_lead_age_and_reserved_expiry(self):
        def plan(now, notice, last=0, used=0, end=40, lead=6):
            return reserve(14, 6, end, lead, now, last, used, notice)

        self.assertEqual(plan(13, [10, 12]), {"slot": 20, "action": "wait", "next": 20})
        self.assertEqual(
            plan(14, [10, 12]), {"slot": 20, "action": "early", "next": 34}
        )
        self.assertEqual(plan(15, [10, 12])["action"], "wait")
        self.assertEqual(
            plan(20, None, 14, 10), {"slot": 20, "action": "wait", "next": 34}
        )
        self.assertEqual(
            plan(20, None, 6), {"slot": 20, "action": "planned", "next": 34}
        )
        self.assertEqual(
            plan(21, None, 20, end=27), {"slot": None, "action": "end", "next": None}
        )
        self.assertEqual(plan(19, [10, 18], 6, 5, lead=0)["action"], "wait")
        self.assertEqual(plan(32, [19, 30], 20, 19)["action"], "wait")
        self.assertEqual(plan(32, [21, 30], 20, 19)["action"], "early")

    def test_replay_has_no_extra_slots(self):
        for period in (2, 3, 4):
            for phase in range(1, period + 1):
                for lead in range(period):
                    for arrivals in itertools.product((False, True), repeat=7):
                        calls = {}
                        last = 0
                        for today in range(1, 9):
                            event = (
                                [today - 1, today]
                                if today > 1 and arrivals[today - 2]
                                else None
                            )
                            args = (period, phase, 8, lead, today)
                            decision = reserve(*args, last, 0, event)
                            if decision["action"] in ("planned", "early"):
                                slot = decision["slot"]
                                self.assertNotIn(slot, calls)
                                self.assertTrue(slot - lead <= today <= slot)
                                calls[slot] = today
                                last = today
                                self.assertEqual(
                                    reserve(*args, last, 0, event)["action"], "wait"
                                )
                        self.assertEqual(list(calls), list(range(phase, 9, period)))

    def test_inputs_fail_closed(self):
        base = [7, 5, 25, 6, 10, 5, 3, [6, 9]]
        for idx, value in (
            (0, 0),
            (1, 8),
            (2, 9),
            (3, 7),
            (4, True),
            (5, 11),
            (6, 5),
            (7, [1, 11]),
            (7, [6, 6]),
            (7, [True, 9]),
            (7, {}),
        ):
            with self.subTest(idx=idx, value=value), self.assertRaises(ValueError):
                reserve(*(base[:idx] + [value] + base[idx + 1 :]))

    def test_compare_historical_endpoints(self):
        doc = study.verify()
        tampered = copy.deepcopy(doc)
        tampered["groups"]["earlier"]["14"][6]["loss"] += 1
        with self.assertRaises(ValueError):
            study.validate(tampered)
        self.assertEqual(doc["groups"]["earlier"]["7"][6]["hit"], 74099)
        self.assertEqual(doc["groups"]["earlier"]["14"][-1]["loss"], 7571)
