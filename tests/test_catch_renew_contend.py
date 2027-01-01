"""Frozen four-way stock contention and paused two-product controls."""

import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_renew_contend as ct


class Contention(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = ct.read()
        cls.raw = cls.doc["raw"]
        cls.rows = cls.raw["rows"]

    def test_reconstruct(self):
        races, control = ct.audit(self.doc)
        self.assertEqual(
            (races["rounds"], races["starts"], races["cart_matches"], races["held"]),
            (36, 144, 144, 60),
        )
        self.assertEqual((races["within_5ms"], races["coincident"]), (36, 36))
        self.assertEqual(races["spread_us"], [0, 30, 3167])
        self.assertEqual(races["overlap_us"], [1815, 2213.5, 7144])
        for value in (races, control):
            self.assertEqual(
                [value[k] for k in ("partial", "over", "mismatch")], [0, 0, 0]
            )
        self.assertEqual(
            [v["held"] for v in self.doc["by_group"].values()], [6, 18, 6, 12, 6, 12]
        )
        self.assertEqual((races["active_retry"], races["after_release"]), (0, 36))

    def test_guest_and_rejections(self):
        calls = [g for batch in self.rows[:36] for g in batch["guests"]]
        self.assertEqual(sum(len(g["cart"]) for g in calls), 324)
        self.assertEqual(
            Counter(g["attempt"]["result"] for g in calls),
            {"ok": 60, "woocommerce_product_not_enough_stock": 84},
        )
        self.assertFalse(ct.check_cart([[200, [0, 0], 0, 0], [400, [], 0, 0]], "A"))
        self.assertTrue(
            ct.check_cart(
                [[200, [0, 0], 0, 0], [201, [0, 1], 1, 30000], [201, [1, 1], 2, 60000]],
                "BA",
            )
        )
        with self.assertRaises(ValueError):
            ct.check_cart([[200, [0, 0], 0, 0], [201, [1, 0], 1, 30000]], "AA")

    def test_ledger_against_status(self):
        labels = ["AB", "A"]
        a, b = {"result": "ok"}, {"result": "not_reserved"}
        self.assertEqual(
            ct.stage([[1, 0], [0, 0]], [a, b], labels, [1, 1])["partial"], [0]
        )
        self.assertTrue(ct.stage([[1, 1], [1, 0]], [a, a], labels, [1, 1])["over"])
        self.assertTrue(ct.stage([[1, 1], [0, 0]], [b, a], labels, [1, 1])["mismatch"])
        self.assertFalse(ct.stage([[1, 1], [0, 0]], [a, b], labels, [1, 1])["mismatch"])

    def test_order_capacity(self):
        orders = ["AB", "BA", "A", "B"]
        self.assertEqual(ct.max_orders([1, 1], orders), 2)
        self.assertEqual(ct.serial_sets([1, 1], orders), {(0,), (1,), (2, 3)})
        self.assertEqual(ct.max_orders([3, 1], ["AA"] * 4), 1)
        self.assertEqual(ct.remaining([[2, 0]], [3, 1]), [1, 1])
        self.assertFalse(ct.fits("AA", [1, 1]))

    def test_control_occupancy(self):
        for row in self.rows[36:]:
            a, b = (g["attempt"] for g in row["guests"])
            self.assertLess(a["queries"][-1][-1], b["start"])
            self.assertLess(b["end"], a["resume"])
            self.assertEqual(row["during"]["ledger"], [[1, 0], [0, 0], [0, 1]])
            self.assertEqual(row["waiting"]["ledger"], row["during"]["ledger"])
            self.assertEqual(row["settled"]["ledger"], [[0, 0], [0, 0], [0, 1]])
            self.assertEqual(row["retried"]["ledger"], [[0, 0], [1, 0], [0, 1]])
            self.assertEqual(row["closed"]["counts"], [0, 0, 0])
        self.assertEqual(
            [
                self.doc["intervention"][k]
                for k in ("observed_partial", "denied", "cleaned", "retry_ok")
            ],
            [3] * 4,
        )

    def test_signals(self):
        self.assertEqual(
            ct.signals("AA", [[3, 3, 2], [1, 1, 0]]),
            {"on_hand": True, "one": True, "quantity": False},
        )
        self.assertFalse(ct.signals("AB", [[4, 4, 2], [1, 1, 1]])["one"])
        p = self.doc["exploratory"]
        for mode, fail in zip(("on_hand", "one", "quantity"), (36, 7, 0), strict=True):
            self.assertEqual(p["active"][mode]["would_fail"], fail)
            self.assertEqual(p["before"][mode]["would_fail"], 84)
            self.assertEqual(p["released"][mode]["would_attempt"], 36)
            self.assertEqual(p["released"][mode]["would_miss"], 0)

    def test_clock_and_state_integrity(self):
        for i, key, val in (
            (0, "counts", [4, 4, 0]),
            (0, "inventory", [[1, 1, 0], [1, 1, 0]]),
            (36, "start", 0),
        ):
            with self.subTest(key=key):
                change = deepcopy(self.rows[i])
                change["settled"][key] = val
                with self.assertRaises(ValueError):
                    ct.validate_wave(change, i, 0)
        change = deepcopy(self.rows[36])
        change["guests"][0]["attempt"]["resume"] = change["waiting"]["end"] - 1
        with self.assertRaises(ValueError):
            ct.validate_wave(change, 36, 0)
        change = deepcopy(self.rows[0])
        change["guests"][0]["gate"] += 1
        with self.assertRaises(ValueError):
            ct.validate_wave(change, 0, 0)

    def test_no_private_fields_and_pin(self):
        raw = ct.OUT.read_bytes().lower()
        for fragment in (
            b"order_id",
            b"cart-token",
            b"billing_address",
            b"customer_id",
            b"nonce",
            b"session",
            b"shipping_address",
        ):
            self.assertNotIn(fragment, raw)
        d = deepcopy(self.doc)
        d["analysis"][0]["granted"] = []
        with self.assertRaises(ValueError):
            ct.audit(d)
        d = deepcopy(self.doc)
        d["raw"]["rows"][0]["guests"][0]["ready"] -= 1
        with self.assertRaises(ValueError):
            ct.audit(d)


if __name__ == "__main__":
    unittest.main()
