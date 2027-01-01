"""Retained history must not be used as a current quote."""

import copy
import unittest

from optional import catch_renew_dropboard_log as log


class DropLogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = log.read()
        cls.visits = cls.doc["shop"]["visits"]
        cls.result = log.audit(cls.doc)

    def test_timer_cannot_recover_a_closed_offer(self):
        plain = self.result["timer"]
        retained = self.result["timer_log"]
        self.assertEqual(plain["found"], [["OW-C", 3]])
        self.assertEqual(retained["found"], [["OW-C", 3], ["OW-D", 6]])
        self.assertEqual(plain["current"], retained["current"])
        self.assertEqual(retained["current"], [["OW-C", 3]])
        final = self.visits[5]["slow"]["value"]
        self.assertEqual(
            [log.amounts(row)["OW-D"] for row in final["rows"]], [100000, 120000]
        )
        self.assertEqual(log.amounts(final["now"])["OW-D"], 120000)
        self.assertEqual(
            self.visits[5]["carts"]["OW-D"]["result"]["total_price"], "120000"
        )

    def test_equal_cadence_control(self):
        self.assertEqual(self.result["stored"], 4)
        self.assertEqual(self.result["cart_checks"], 16)
        fast = self.result["fast_log"]
        self.assertEqual(fast, self.result["same_fast_current_only"])
        self.assertEqual(fast["current"], [["OW-C", 2], ["OW-D", 4]])
        self.assertEqual(
            (
                self.result["timer"]["calls"],
                self.result["timer_log"]["calls"],
                fast["calls"],
            ),
            (3, 3, 8),
        )
        self.assertEqual(
            self.result["D_ms_from_save"],
            {"poll": 855, "basket": 2116, "next_write": 2299, "timer_log": 5316},
        )
        self.assertEqual(
            [self.result[k]["cli_ms"] for k in ("timer", "timer_log", "fast_log")],
            [2576, 2619, 6912],
        )

    def test_cursor_noop_and_excluded_sku(self):
        polls = [v["fast"]["value"] for v in self.visits]
        self.assertEqual([p["next"] for p in polls], [0, 1, 1, 2, 3, 3, 4, 4])
        self.assertEqual(polls[3], self.visits[3]["retry"]["value"])
        self.assertEqual(len(polls[6]["rows"]), 1)
        self.assertEqual(log.amounts(polls[6]["now"]), log.amounts(polls[5]["now"]))
        self.assertEqual(polls[7]["rows"], [])
        self.assertNotIn("OW-Z", polls[7]["now"])
        self.assertEqual(self.doc["shop"]["future"], [1, 0])

    def test_reject_independently_changed_evidence(self):
        for path, bad in [
            ((3, "retry", "value", "next"), 3),
            ((4, "edit", "begin"), 1),
            ((5, "slow", "value", "rows"), []),
            ((5, "slow", "value", "now"), self.visits[3]["fast"]["value"]["now"]),
            ((5, "direct", "value"), "fake"),
            ((3, "carts", "OW-D", "result", "total_price"), "120000"),
            ((6, "edit", "changes"), ["price"]),
            ((7, "edit", "signals"), [1]),
        ]:
            with self.subTest(path=path):
                doc = copy.deepcopy(self.doc)
                target = doc["shop"]["visits"]
                for k in path[:-1]:
                    target = target[k]
                target[path[-1]] = bad
                with self.assertRaises(ValueError):
                    log.audit(doc)
