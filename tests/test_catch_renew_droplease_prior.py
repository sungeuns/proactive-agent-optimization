"""Independent checks of eligibility, information cutoffs and future status."""

import itertools
import json
import unittest
from hashlib import sha256

from optional import catch_renew_droplease_prior as lease


class DropLeasePriorTest(unittest.TestCase):
    def test_future_all_combinations(self):
        for path in itertools.product((-1, 0, None, 80, 100, 110, 111), repeat=4):
            obs = lease.outcomes(100, path)
            self.assertEqual(obs["exact"], path == (100,) * 4)
            self.assertEqual(obs["cap"], all(v in (80, 100) for v in path))
            self.assertEqual(obs["cap10"], all(v in (80, 100, 110) for v in path))
            self.assertEqual(
                obs["contradiction"], any(v in (-1, 80, 110, 111) for v in path)
            )
            self.assertEqual(
                obs["capContradiction"], any(v in (-1, 110, 111) for v in path)
            )
            self.assertEqual(obs["returned"], path[-1] == 100 and obs["contradiction"])
            all_sold = all(v in (80, 100, 110, 111) for v in path)
            amounts = [max(v - 100, 0) for v in path] if all_sold else [0]
            self.assertEqual(obs["honorCents"], max(amounts))
            self.assertEqual(obs["cheaperCents"], 20 if all_sold and 80 in path else 0)
            self.assertEqual(
                obs["observed"], sum(path[:j] == (100,) * j for j in range(1, 5))
            )

    def test_history_is_causal_including_early_failure(self):
        past = [200, 100, 100, 100, 100, 200, 200, 200]
        self.assertEqual(
            set(lease.screen(past, 100, 3)), {"all", "ready7", "prior", "seen", "joint"}
        )
        # The last cut at index 5 has only two subsequent observations. It does
        # not replace the latest completely observed cut at index 1.
        partial = [200, 100, 100, 100, 100, 90, 150, 150]
        self.assertIn("prior", lease.screen(partial, 100, 3))
        self.assertNotIn("prior", lease.screen(partial + [150], 100, 3))
        for future in ([100] * 7, [None] * 7, [-1] * 7, [101] * 7):
            out = lease.blank()
            lease.update(out, past, 100, future)
            for h in lease.PERIODS:
                issued = {
                    key for key in lease.FILTERS if out[str(h)]["rows"][key]["n"] == 1
                }
                self.assertEqual(issued, set(lease.screen(past, 100, h)))
        with self.assertRaises(ValueError):
            lease.screen([100] * 7, 100, 1)

    def test_calendar_works_in_days_and_does_not_see_tomorrow(self):
        self.assertEqual(lease.duration([True], 1), 6)
        self.assertEqual(lease.duration([True], 2), 3)
        self.assertEqual(lease.duration([True, False, False, False], 2), 0)
        self.assertEqual(lease.duration([True] + [False] * 7, 1), 1)
        before = dict.fromkeys(range(100), 100)
        self.assertTrue(lease.marked(before, {**before, 0: 110}))
        self.assertFalse(
            lease.marked({**before, 100: 100}, {**before, 0: 110, 100: 100})
        )
        self.assertFalse(lease.marked(before, {0: -1}))
        prefix = [{"x": 120, "y": 80}] * 7 + [{"x": 100, "y": 100}]
        early = lease.evaluate(prefix + [{"x": 100, "y": 150}] * 7)
        late = lease.evaluate(prefix + [{"x": 145, "y": 100}] * 7)
        for trial in (early, late):
            self.assertEqual(trial["calendar"]["week"]["promised"], 6)
        self.assertEqual(early["calendar"]["week"]["kept"], 6)
        self.assertEqual(late["calendar"]["week"]["kept"], 0)

    def test_no_lookahead_disguised_as_delayed_issuance(self):
        out = lease.blank()
        lease.update(out, [120] * 7, 100, [100, -1, 100])
        lease.update(out, [120] * 7, 100, [0, 100, 100])
        rows = out["3"]["rows"]
        self.assertEqual(rows["delayed"]["n"], 1)
        self.assertEqual(rows["delayed"]["contradiction"], 1)
        self.assertEqual(rows["all"]["atEnd"], 2)
        self.assertEqual(rows["all"]["interruptedUnknown"], 1)
        self.assertEqual(rows["all"]["returned"], 1)
        self.assertEqual(out["7"]["outside"], 2)

    def test_provenance_and_accounting(self):
        raw = lease.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), lease.PIN)
        data = json.loads(raw)
        lease.verify(data)
        group = data["groups"]["colesDaily"]["stores"]["0"]
        self.assertEqual(group["terms"]["7"]["rows"]["all"]["exact"], 2067)
        self.assertEqual(group["terms"]["7"]["rows"]["stable7"]["contradiction"], 10688)
        group["calendar"]["4"]["observed"] -= 1
        with self.assertRaises(ValueError):
            lease.verify(data)
        with self.assertRaises(ValueError):
            lease.main(["--write"])

    def test_optimistic_recheck_limit_and_hold_cost(self):
        groups = json.loads(lease.OUT.read_bytes())["groups"]
        for g in groups.values():
            for store, trace in g["stores"].items():
                book = trace["calendar"]
                longest = 0
                for k in range(1, 8):
                    z = book[str(k)]
                    checks = z["contradiction"] + z["unknown"]
                    self.assertEqual(checks, z["n"] - z["exact"])
                    if 10 * checks <= z["n"]:
                        longest = k * g["interval"]
                self.assertEqual(
                    longest, {"0": 5, "205": 2, "1002": 4, "1003": 4}[store]
                )
        coles = groups["colesDaily"]["stores"]["0"]["calendar"]
        self.assertEqual(coles["7"]["protect"], 10709)
        self.assertEqual(coles["7"]["honorCents"], 4277956)
        self.assertEqual(coles["7"]["cheaperCents"], 5787)
        self.assertEqual(coles["7"]["observed"], 82603)


if __name__ == "__main__":
    unittest.main()
