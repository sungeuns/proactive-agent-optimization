import hashlib
import json
import unittest
from collections import Counter
from fractions import Fraction
from itertools import permutations, product

from optional import catch_echo_replay as lab
from optional.catch_echo_replay import Batch, Reply, Transition


class EchoReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(lab.FILE.read_bytes())
        cls.data = cls.saved["results"]

    def test_plan_and_replay(self):
        plan = lab.PLAN.read_bytes().split("## 첫 결과".encode())[0].rstrip() + b"\n"
        self.assertEqual(
            hashlib.sha256(plan).hexdigest(),
            "766320b8247bd6f797016220b1c36e2d1bc4699394056681df254924cdd93d86",
        )
        lab.verify(self.saved)

    def test_malformed_record(self):
        changed = json.loads(lab.FILE.read_bytes())
        changed["results"]["netiv_nov"]["all_stale"]["stale"]["exact"] += 1
        with self.assertRaises(ValueError):
            lab.verify(changed)

    def test_mismatched_public_fee_rejected(self):
        row = json.loads((lab.BASE / "catch-fare-shop.json").read_bytes())["rounds"][0]
        bills = row["full"]["bills"]
        bills[0]["fee"] += 1
        bills[0]["total"] += 1
        with self.assertRaises(ValueError):
            lab.view(**row["view"], bills=bills, size=100)

    def test_mismatched_request_on_retry(self):
        first = Reply(0, "cached", False)
        for echo in (0, 1, 3, None, True):
            failed = lab.checked([first, Reply(echo, "current", True)])
            self.assertEqual(failed.selection, "hold")
            self.assertEqual(failed.origin_calls, 1)
        self.assertEqual(
            lab.checked([first, Reply(2, "current", True)]).selection, "current"
        )
        with self.assertRaises(ValueError):
            lab.checked([first] * 3)

    def test_new_echo_does_not_certify_old_payload(self):
        self.assertEqual(lab.checked([Reply(1, "cached", True)]).selection, "cached")
        for entry in self.data.values():
            m = entry["all_stale"]
            for key in ("wrong", "exact", "missed"):
                self.assertEqual(m["stale"][key], m["rewrapped"][key])

    def test_expiry_at_current_day_and_absent_branch(self):
        dates = ["2026-11-01", "2026-11-02", "2026-11-03"]
        groups = [[[[[1, 1, 1, 2, 1], "branch", [1, 1, 1, 3, 1]], 4]]]
        (batch,) = lab.panels(groups, dates)
        report = lab.replay([batch])
        self.assertEqual(report["context"]["expired"], 4)
        self.assertEqual(report["context"]["entered"], 0)
        self.assertEqual(report["all_stale"]["reopen_group"]["missed"], 4)
        self.assertEqual(report["all_stale"]["include_expired"]["missed"], 0)

    def test_all_previously_held_is_a_counterexample(self):
        report = lab.replay([Batch([Transition(None, None, "fresh", 4)], True)])
        m = report["all_stale"]
        for mode in ("include_expired", "reopen_group", "positive_only"):
            self.assertEqual(m[mode]["missed"], 4)
        self.assertEqual(m["retry"]["new_exact"], 4)
        self.assertEqual(m["retry_stale"]["new_exact"], 0)

    def test_single_transition_against_direct_enumeration(self):
        for before, current in product((None, "x", "y"), repeat=2):
            batch = Batch([Transition(before, before, current, 1)], before != current)
            totals = lab.count(batch)
            stale = lab.score(batch, totals, "stale")
            self.assertEqual(
                stale["wrong"], int(before is not None and before != current)
            )
            self.assertEqual(
                stale["missed"], int(current is not None and before != current)
            )
            self.assertEqual(
                lab.score(batch, totals, "conditional")["bodies"],
                int(before != current),
            )

    def test_shuffle_with_remainder_against_all_orders(self):
        for positive in range(5):
            rows = [Transition("a", "a", "a", positive)] if positive else []
            rows.extend(
                [Transition(None, None, "new", 1), Transition("b", None, "new", 1)]
            )
            totals = lab.count(Batch(rows, True))
            n = totals["items"]
            for k in (1, 2, 3, 4, 6):
                observed = Counter()
                cases = 0
                for perm in permutations(range(n)):
                    cases += 1
                    for i in range(0, n, k):
                        block = perm[i : i + k]
                        open_group = any(x < positive for x in block)
                        observed.update(
                            calls=1 + open_group,
                            missed=len(block) * (not open_group),
                            new_missed=int(positive in block and not open_group),
                        )
                self.assertEqual(
                    lab.split(totals, k),
                    {key: Fraction(val, cases) for key, val in observed.items()},
                )

    def test_deadline_inclusive_and_delay_additive(self):
        batch = Batch([Transition(None, None, "new", 1)], True, 5, 5, 250)
        timing = lab.replay([batch])["timing"]
        self.assertEqual(timing["300-50"]["new_exact"], 1)
        self.assertEqual(timing["300-100"]["new_exact"], 0)
        self.assertEqual(timing["500-100"]["new_exact"], 1)

    def test_same_body_different_discovery(self):
        for entry in self.data.values():
            m = entry["all_stale"]
            for key in ("calls", "origin", "rows", "bodies"):
                self.assertEqual(m["positive_only"][key], m["reopen_group"][key])
            self.assertEqual(m["positive_only"]["new_exact"], 0)
            self.assertEqual(m["retry"]["exact"], m["origin"]["exact"])
        self.assertEqual(
            self.data["netiv_nov"]["all_stale"]["reopen_group"]["missed"], 31
        )
        self.assertEqual(self.data["fare_95000"]["all_stale"]["stale"]["wrong"], 171)

    def test_conditional_stable_body_and_mixed_costs(self):
        stable = self.data["pool"]
        self.assertEqual(stable["all_stale"]["conditional"]["bytes"], 0)
        self.assertEqual(stable["all_stale"]["conditional"]["origin"], 15)
        self.assertEqual(stable["expected"]["10"]["retry"]["calls"], 16.5)
        self.assertEqual(
            self.data["fare_95000"]["expected"]["1"]["stale"]["wrong"], 1.71
        )
