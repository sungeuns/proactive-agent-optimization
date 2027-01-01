"""Verified re-encoding, baseline loss and current-price-only replay."""

import json
import unittest

from optional import catch_renew_wirecost as w


class WireCost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = w.compute()
        cls.all = cls.report["groups"]["all"]
        cls.case = w.b.read()["main"]["cases"][0]
        cls.at = cls.case["at"]
        cls.first, cls.mid, cls.final = (
            w.p.public(i, cls.case["docs"][str(i)], "proof") for i in range(1, 4)
        )

    def test_frozen_report(self):
        self.assertEqual(w.b.sha(w.FILE.read_bytes()), w.PIN)
        self.assertEqual(json.loads(w.FILE.read_bytes()), self.report)
        self.assertEqual(
            self.report["observed_18_hit_goal_requests_body"]["proof"],
            [14, 15, 32, 31434],
        )
        self.assertEqual(
            [r["j"] for r in self.report["records"]], [j for j in range(18) if j != 14]
        )
        self.assertEqual(self.all["changed_counts"], {"0": 1, "1": 10, "8": 6})
        self.assertEqual(self.all["selected"], 14)
        with self.assertRaises(ValueError):
            w.measure(w.b.read()["main"]["cases"][14])

    def test_replay_decisions(self):
        for name, n in self.all["decision_matches"].items():
            self.assertEqual(
                n, 3 if name.startswith(("current_full", "current_only")) else 17, name
            )
        for row in self.report["records"]:
            self.assertIsNone(row["decisions"]["current_full"])
            self.assertEqual(
                row["decisions"]["current_replay_offsets_batch"], row["chosen"]
            )

    def test_wrong_table_same_version(self):
        v, t, rows = json.loads(self.first)
        rows[-1][1] -= 1
        stale = w.encode([v, t, rows])
        w.p.read(stale, self.at, True)
        for method in ("cells", "rows", "compact"):
            packet = w.pack(method, self.final, self.first)
            for base in (None, stale, self.mid, self.final):
                with self.assertRaises(ValueError):
                    w.unpack(method, packet, self.at, True, base)
        packet = w.pack("trusted", self.final, self.first)
        self.assertNotEqual(
            w.unpack("trusted", packet, self.at, True, stale), self.final
        )

    def test_lost_or_reordered(self):
        for method in w.PATCH:
            packet = w.pack(method, self.final, self.mid)
            for bad in (None, self.first, self.final):
                with self.assertRaises(ValueError):
                    w.unpack(method, packet, self.at, True, bad)
            self.assertEqual(
                w.unpack(method, packet, self.at, True, self.mid), self.final
            )
        for method in (*w.FULL, "offsets"):
            self.assertEqual(
                w.unpack(method, w.pack(method, self.final), self.at, True), self.final
            )

    def test_shape_and_time(self):
        for col in ([], [1], [1, 1], [0, 2, 3], list(range(160, 144, -1))):
            self.assertEqual(w.expand(w.vector(col), len(col)), col)
        for j, x in ((2, 0), (2, 101), (3, 0), (3, 99), (3, 100), (3, 1)):
            self.assertEqual(w.offset(j, w.offset(j, x, 100), 100, True), x)
        raw = w.pack("cells", self.final, self.first)
        with self.assertRaises(ValueError):
            w.unpack("cells", raw + " ", self.at, True, self.first)
        with self.assertRaises(ValueError):
            w.unpack("cells", raw, self.case["end"], False, self.first)

    def test_bytes(self):
        totals = self.all["bytes"]
        self.assertEqual(totals["columns"], [5321, 2076, 2076])
        self.assertEqual(totals["cells"], [2616, 1938, 1936])
        self.assertEqual(totals["offsets"], [3498, 1882, 1882])
        self.assertEqual(
            self.all["late_loss"]["cells"], w.add(totals["columns"], totals["cells"])
        )
        self.assertEqual(
            self.all["with_initial_columns"]["current_replay_offsets_batch"][1], 2980
        )
        sparse = self.report["groups"]["one"]["bytes"]
        dense = self.report["groups"]["many"]["bytes"]
        self.assertLess(sparse["cells"][1], sparse["columns"][1])
        self.assertGreater(dense["cells"][1], dense["columns"][1])
        self.assertGreater(totals["compact"][1], totals["compact"][0])


if __name__ == "__main__":
    unittest.main()
