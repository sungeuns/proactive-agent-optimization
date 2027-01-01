"""Stored observations only. No PHP, FIFO or database is opened."""

import unittest
from copy import deepcopy

from optional import notice_woo as n


class NoticeHooks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = n.read()
        cls.gate = n.read(True)

    def test_price_and_fee_effects(self):
        result = n.detection(self.first)
        self.assertEqual((result["changed"], result["unchanged"]), (46, 14))
        for key, counts in (
            ("product", [14, 32, 2]),
            ("proposal", [40, 6, 11]),
            ("pre", [42, 4, 7]),
            ("post", [42, 4, 6]),
        ):
            self.assertEqual(
                [result["signals"][key][event] for event in ("hit", "missed", "extra")],
                counts,
            )
        thresholds = n.thresholds(self.first)
        self.assertEqual(thresholds["actual"]["above"], 22)
        self.assertEqual(thresholds["before"]["above"], 20)
        self.assertEqual(thresholds["signals"], 169)

    def test_rollback_and_restore(self):
        rollback, restore = self.first["rows"][2:4]
        self.assertEqual(rollback["cart"], n.BASE)
        self.assertEqual(rollback["events"][-2][0], "after:pack")
        self.assertLess(rollback["events"][-2][1], rollback["events"][-1][1])
        self.assertEqual(restore["cart"], n.BASE)
        self.assertEqual(sum(e[0] == "after:pack" for e in restore["events"]), 2)

    def test_paired_timing_bounds(self):
        for group in n.timing(self.first).values():
            for key in ("filter", "before"):
                prev = [12, 12]
                for ms in (0, 1, 10, 50, 250):
                    lo, hi = group[key]["bounds"][str(ms)]
                    self.assertTrue(
                        0 <= lo <= hi <= 12 and lo <= prev[0] and hi <= prev[1]
                    )
                    prev = [lo, hi]
        prices = [r["events"] for r in self.first["rows"][24:] if r["op"] == "price"]
        self.assertEqual(
            n.timing(self.first)["price"]["before"]["bounds"]["0"],
            [
                sum(trace[1][3] < trace[index][1] for trace in prices)
                for index in (2, 3)
            ],
        )

    def test_reader_in_uncertain_interval_is_not_early(self):
        data = deepcopy(self.first)
        for row in data["rows"][24:]:
            if row["op"] == "price":
                trace = row["events"]
                trace[1][3] = (trace[2][1] + trace[3][1]) // 2
        self.assertEqual(n.timing(data)["price"]["before"]["bounds"]["0"], [0, 12])

    def test_ack_and_omission(self):
        result = n.delayed(self.gate)
        for delay in (1, 10, 50, 250, -1, -2):
            self.assertEqual(result[delay]["matched"], 6 if delay > 0 else 0)
            self.assertEqual(result[delay]["saved"], 6)
            self.assertGreater(result[delay]["to_sql_us"][0], 0)

    def test_numeric_and_hook_mutations(self):
        for gate, path, bad in [
            (False, ("orders",), 1),
            (False, ("rows", 0, "status"), False),
            (False, ("rows", 1, "cart", 2), 2200),
            (False, ("rows", 2, "events", -1, 0), "ack"),
            (False, ("rows", 4, "events", 0, 3), 1),
            (False, ("rows", 5, "events", 0, 1), 0),
            (False, ("rows", 9, "events", 0, 0), "filter:free"),
            (False, ("rows", 13, "status"), 200),
            (False, ("rows", 14, "status"), 400),
            (False, ("rows", 17, "cart", 1), 2500),
            (False, ("rows", 25, "events", 1, 2), 1),
            (False, ("rows", 30, "events", 0, 3), 0),
            (False, ("rows", 59, "done"), 1),
            (True, ("delays", 1), 10),
            (True, ("rows", 25, "events", 2, 0), "ack"),
            (True, ("rows", 34, "events", 2, 0), "timeout"),
            (True, ("rows", 10, "events", 1, 3), 10**17),
        ]:
            data = deepcopy(self.gate if gate else self.first)
            target = data
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = bad
            with self.subTest(path=path), self.assertRaises(ValueError):
                n.verify(data, gate)
