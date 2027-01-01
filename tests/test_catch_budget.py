"""Quarter-window replay, period isolation, boundaries and packaged inputs."""

import itertools
import unittest
from copy import deepcopy

from optional import catch_budget as study
from tools import offerwatch_catch_budget as timer
from tools.offerwatch_catch_local import describe_timers


class TimerTests(unittest.TestCase):
    def test_all_launch_orders_against_independent_event_loop(self):
        patterns = list(timer.feasible(3))
        self.assertEqual(len(patterns), 61)
        for durations in itertools.product(range(1, 6), repeat=3):
            hist = {"".join(map(str, durations)): 1}
            for starts in patterns:
                attempts = 0
                future = set()
                for t in range(5):
                    if t in future or t == 4:
                        break
                    for i, at in enumerate(starts):
                        if at == t:
                            attempts += 1
                            future.add(t + durations[i])
                self.assertEqual(
                    timer.score(hist, starts), (int(min(future) > 4), attempts)
                )

    def test_past_selects_schedule_never_future(self):
        early = {"15": 3, "52": 1}
        test = {"15": 1, "51": 1, "55": 1}
        data = timer.assess(early, test)
        alt = timer.assess(early, {"51": 99})
        for key, item in data["policies"].items():
            self.assertEqual(
                item["start_quarters"], alt["policies"][key]["start_quarters"]
            )
        arm = data["policies"]["limit_15"]
        self.assertEqual(arm["start_quarters"], [0, 1])
        self.assertEqual(arm["train_attempts"], 5)
        self.assertEqual(arm["test_attempts"], 5)
        self.assertEqual(arm["test_misses"], 1)
        self.assertFalse(arm["within_budget"])
        self.assertEqual(arm["passed"], {"parallel_1": [], "parallel_2": []})
        self.assertEqual(data["common_misses"], 1)
        self.assertEqual(alt["policies"]["limit_15"]["passed"]["parallel_1"], [])

    def test_ties_trigger_no_more_starts_and_never_claim_zero_reference(self):
        self.assertEqual(timer.score({"111": 10}, (1, 0, 1)), (0, 10))
        self.assertEqual(timer.score({"325": 4}, (1, 0, 1)), (0, 12))
        self.assertEqual(timer.score({"455": 9}, (0, 0, 0)), (0, 27))
        result = timer.assess({"111": 1}, {"111": 1})
        self.assertEqual(result["policies"]["limit_30"]["passed"]["parallel_1"], [])
        always = timer.assess({"155": 1, "511": 1}, {"155": 100, "511": 1})
        self.assertEqual(
            always["policies"]["limit_30"]["passed"]["parallel_1"], [10, 100]
        )

    def test_csv_inclusive_and_private(self):
        self.assertEqual(
            [
                timer.band(str(v), 1000)
                for v in (1, 250, 251, 500, 501, 750, 751, 1000, 1001)
            ],
            list("112233445"),
        )
        csv = b"\xef\xbb\xbfsplit,a_ms,b_ms,c_ms\r\ntrain,1,100,-\r\ntest,-,-,500"
        data = timer.from_csv(csv, 500)
        self.assertEqual(data["common_misses"], 0)
        self.assertFalse(data["sent"])
        self.assertIn("A 0ms", describe_timers(data))
        for invalid in (0, 86400001, True, None):
            with self.assertRaises(ValueError):
                timer.from_csv(csv, invalid)
        for row in (
            b"train,2,2,2",
            b"test,0,1,1",
            b"test,01,1,2",
            b"test,9,2",
            b"test,2,3,PRIVATE",
            b"test,1.0,3,4",
            b"test,-,3,",
            b"x" * 90,
        ):
            with self.assertRaises(ValueError) as error:
                timer.from_csv(csv + b"\n" + row, 1000)
            self.assertNotIn("PRIVATE", str(error.exception))
        for raw in (
            b"",
            b"split,a_ms,b_ms\ntest,3,4",
            b"split,a_ms,b_ms\ntrain,-,-",
            b"split,a_ms\ntrain,5",
        ):
            with self.assertRaises(ValueError):
                timer.from_csv(raw, 1000)

    def test_date_and_bus_partition_and_tampering(self):
        doc = study.read()
        case = doc["stability"]
        self.assertEqual(case["all"]["n"], 3734)
        self.assertEqual(case["all"]["three"], 35)
        self.assertEqual(sum(r["tenfold"][0] for r in case["Timestamp"]["without"]), 18)
        self.assertEqual(sum(r["tenfold"][0] for r in case["bus"]["without"]), 2)
        altered = deepcopy(doc)
        altered["panels"]["HTTPS_1000"]["report"]["policies"]["limit_20"][
            "test_misses"
        ] -= 1
        with self.assertRaises(ValueError):
            study.check(altered)
        altered = deepcopy(doc)
        altered["blocks"]["bus"].pop()
        with self.assertRaises(ValueError):
            study.check(altered)
