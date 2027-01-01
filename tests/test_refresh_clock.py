import json
import unittest
from pathlib import Path

from tools import refresh_clock as clock


class RefreshClock(unittest.TestCase):
    def setUp(self):
        self.row = json.loads(
            (
                Path(__file__).resolve().parents[1] / "examples/wake/response.json"
            ).read_bytes()
        )
        self.t = 1924992000

    def test_sale_boundary_in_seconds(self):
        t = self.t
        edges = [t + 35, t - 33, t + 7, t + 7]
        self.assertEqual(clock.public_ttl(t, 500, edges), 7)
        self.assertEqual(clock.public_ttl(t + 7, 500, edges), 28)
        self.assertEqual(clock.public_ttl(t, 5, edges), 5)
        self.assertEqual(clock.public_ttl(t + 36, 5, edges), 5)
        self.assertEqual(clock.public_ttl(t, 5, []), 5)
        for bad in [False, None, "later", -1, 0, 4102444801, 25.1]:
            with self.assertRaises(ValueError):
                clock.public_ttl(t, 5, [t + 2, bad])
        with self.assertRaises(ValueError):
            clock.public_ttl(t, 0, [])
        with self.assertRaises(ValueError):
            clock.public_ttl(t, 5, [t] * 10001)

    def simulate(self, **diff):
        return clock.simulate(self.row | diff)

    def test_resident_and_wire_time(self):
        t = self.t * 1000
        self.assertEqual(
            self.simulate(),
            {
                "status": "recheck_only",
                "at_ms": t + 30000,
                "wait_ms": 12750,
                "fresh_remaining_ms": 12750,
            },
        )
        self.assertEqual(self.simulate(age="19")["wait_ms"], 5750)
        self.assertEqual(self.simulate(age="0")["wait_ms"], 12750)
        self.assertEqual(self.simulate(age="31")["wait_ms"], 0)
        self.assertEqual(self.simulate(control="PUBLIC, Max-age=30")["wait_ms"], 12750)

    def test_deadline_and_budget_dominate_cache(self):
        t = self.t * 1000
        self.assertEqual(self.simulate(remaining=0)["status"], "budget")
        self.assertEqual(self.simulate(until_ms=t + 30000)["status"], "expired")
        self.assertEqual(self.simulate(now_ms=t + 30001)["at_ms"], t + 30001)
        self.assertEqual(self.simulate(cap_ms=6000)["wait_ms"], 1000)
        self.assertEqual(self.simulate(floor_ms=20000)["wait_ms"], 15000)
        self.assertEqual(
            self.simulate(control="max-age=0", now_ms=t + 12250)["wait_ms"], 1000
        )

    def test_no_guessing_conflicts_or_malformed_headers(self):
        for control in [
            "no-cache,max-age=3",
            "private,public,max-age=5",
            "no-store",
            "max-age=3, MAX-AGE=4",
            "s-maxage=4",
            'max-age="4"',
            "max-age=+5",
            "max-age=86401",
            "max-age=3\r\n",
            "max-age=٠",
        ]:
            with self.subTest(control=control), self.assertRaises(ValueError):
                self.simulate(control=control)
        for field, bad in [
            ("date", self.row["date"].replace("Wed", "Thu")),
            ("date", "Wed, 01 Jan 2031 00:01:00 GMT"),
            ("date", "Wed, 31 Feb 2031 00:00:00 GMT"),
            ("age", 1),
            ("age", "-1"),
            ("age", "3,3"),
            ("age", "1\n"),
            ("sent_ms", self.row["received_ms"] + 1),
            ("floor_ms", 0),
            ("now_ms", 1),
            ("remaining", True),
            ("cap_ms", 999),
            ("token", "foo"),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.simulate(**{field: bad})
        with self.assertRaises(ValueError):
            clock.unique([("remaining", 1), ("remaining", 0)])

    def test_cap_and_deadline_across_restart(self):
        for age in range(50):
            for delta in range(0, 21000, 500):
                now = self.row["received_ms"] + delta
                out = self.simulate(age=str(age), now_ms=now)
                self.assertGreaterEqual(out["wait_ms"], 0)
                self.assertEqual(out["at_ms"], now + out["wait_ms"])
                self.assertGreaterEqual(out["at_ms"], self.row["received_ms"] + 1000)
                self.assertLess(out["at_ms"], self.row["until_ms"])
                self.assertLessEqual(
                    out["wait_ms"], max(1000, out["fresh_remaining_ms"])
                )

    def test_do_not_replace_regular_reads(self):
        t = self.t * 1000
        for budget in (1, 2, 3):
            for s in range(18, 60):
                regular = t + s * 1000
                times = clock.keep_regular(self.row | {"remaining": budget}, regular)[
                    "recheck_only_ms"
                ]
                self.assertEqual(times[-1], regular)
                self.assertLessEqual(len(times), budget)
                self.assertEqual(
                    times[:-1], [t + 30000] if budget >= 2 and s >= 31 else []
                )
        self.assertEqual(clock.keep_regular(self.row, t + 30500)["status"], "too_close")
        for bad in [t, t + 60000, t + 70000, True]:
            with self.assertRaises(ValueError):
                clock.keep_regular(self.row, bad)
        with self.assertRaises(ValueError):
            clock.keep_regular(self.row | {"remaining": 0}, t + 30000)
