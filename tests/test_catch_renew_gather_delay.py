"""Post-hoc timing replay, with exact cutoff and monotonicity checks."""

import json
import unittest

from optional import catch_renew_gather_delay as delay


class GatherDelayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = delay.compute()
        cls.rows = cls.doc["requestTracesNs"]

    def test_replay_matches_pinned_input(self):
        delay.same(self.doc, json.loads(delay.OUT.read_bytes()), "replay")
        for method, rows in self.rows.items():
            self.assertEqual(len(rows), 8)
            self.assertEqual(
                {(r["mode"], r["scene"], r["format"]) for r in rows},
                {
                    (m, s, f)
                    for m in ("first", "repeat")
                    for s in ("add", "remove")
                    for f in ("html", "json")
                },
            )
            self.assertEqual(sum(len(r["offsets"]) for r in rows), 256)
            self.assertEqual(
                sum(r["queries"] for r in rows), 4784 if method == "early" else 2800
            )
            self.assertEqual(delay.score(rows, method == "early", 0, 0), 248)

    def test_strict_deadline_per_eligible_item(self):
        row = {
            "notice": 0,
            "pick": delay.ARRIVAL,
            "gap": 0,
            "query": 0,
            "offsets": [[1, False], [90 * delay.MS - 1, True], [90 * delay.MS, True]],
        }
        self.assertEqual(delay.score([row], True, 0, 0), 1)
        self.assertEqual(delay.score([row], False, 0, 1), 0)
        self.assertEqual(delay.score([row], True, 0, 1), 1)
        self.assertEqual(delay.score([row], True, None, 0), 0)

    def test_delay_is_monotone_and_missing_is_held(self):
        tables = self.doc["confirmed"]
        for table in tables.values():
            self.assertEqual(len(table), len(delay.DELAYS))
            for line in table:
                self.assertEqual(len(line), len(delay.RTTS))
                self.assertEqual(line, sorted(line, reverse=True))
            for col in zip(*table, strict=True):
                self.assertEqual(list(col), sorted(col, reverse=True))
                self.assertEqual(col[-2:], (0, 0))
        for early, late in zip(tables["earlyPatch"], tables["patch"], strict=True):
            self.assertTrue(all(a >= b for a, b in zip(early, late, strict=True)))

    def test_limits_and_counterexample(self):
        self.assertEqual(
            self.doc["allConfirmedMaxExtraRttMsAtZeroDelay"],
            {"patch": 26, "early": 415, "earlyPatch": 506},
        )
        for d, r, expected in (
            (400, 50, [131, 67, 248]),
            (500, 0, [0, 248, 248]),
            (500, 50, [0, 0, 0]),
        ):
            counts = [
                self.doc["confirmed"][m][delay.DELAYS.index(d)][delay.RTTS.index(r)]
                for m in delay.METHODS
            ]
            self.assertEqual(counts, expected)


if __name__ == "__main__":
    unittest.main()
