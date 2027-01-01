"""Exact fixture-only quantity table parsing and outage sensitivity."""

import unittest
from unittest.mock import patch

from optional import catch_renew_quotepulse_table as table


class QuotePulseTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = table.frozen()
        cls.off, cls.on = (s["rows"] for s in cls.data["shops"])
        cls.report = table.analyze(cls.data)

    def test_public_only_and_controls(self):
        public = [{"html": r["html"], "surface": r["surface"]} for r in self.on]
        totals = table.public(public, True)
        singles = table.public(public, True, 1)
        for rows in self.on, self.off:
            self.assertEqual(totals, [r["carts"][1]["total"] for r in rows])
            self.assertEqual(singles, [r["carts"][2]["total"] for r in rows])
        self.assertEqual(totals[7:10], [275560, 289000, 267880])
        self.assertEqual(singles[7:10], [193000, 186280, 193000])
        for i in (2, 10, 15):
            self.assertEqual(totals[i - 1], totals[i])
        self.assertEqual(
            self.report["changes"]["surface"], self.report["changes"]["total"]
        )
        self.assertEqual(len(self.report["changes"]["total"]), 12)
        self.assertEqual(self.report["changes"]["html"], [9, 10])

    def test_disabled_is_not_no_discount(self):
        self.assertEqual(self.report["off_manual_nonempty"], 13)
        self.assertEqual(self.report["changes"]["off_surface"], [])
        for enabled in (None, False, 0, 1, "true"):
            self.assertEqual(table.public(self.off, enabled), [None] * 16)
        self.assertEqual(
            self.report["tests"]["wrongly_assume_on"]["boundary"]["wrong"], 12
        )
        self.assertEqual(self.report["blank"], [1, 7, 14])
        self.assertEqual(self.report["tests"]["empty_unknown"]["boundary"]["hit"], 48)
        self.assertEqual(self.report["cart_if_blank_count"], 3)
        self.assertEqual(
            self.report["tests"]["cart_if_blank"], self.report["tests"]["enabled"]
        )

    def test_inexact_or_inconsistent_labels(self):
        line = self.on[1]["surface"]
        html = self.on[1]["html"]
        for bad in (
            None,
            False,
            0,
            " ",
            line + "\n",
            line + line,
            line.replace(" 2 ", " 1 "),
            line.replace(" 2 ", " 2+ "),
            line.replace("10%", "11%"),
            line.replace("10%", "010%"),
            line.replace("86,400", "86,401"),
            line.replace("86,400", "86400"),
            line.replace("86,400", "８6,400"),
            line.replace("&#8361;", "₩"),
            line.replace("local", "elsewhere"),
        ):
            with self.subTest(text=bad):
                self.assertIsNone(table.amount(bad, html, enabled=True))
        for order in (0, 3, 2.0, True, None):
            self.assertIsNone(table.amount(line, html, enabled=True, quantity=order))
        for price in (self.on[8]["html"], html[::-1], [], None):
            self.assertIsNone(table.amount(line, price, enabled=True))
        self.assertIsNone(table.amount("", html, enabled=True, trust_empty=False))

    def test_all_caps_against_reverse_orders(self):
        actual = [r["carts"][1]["total"] for r in self.off]
        limits = {280000}
        for total in actual:
            limits.update((total - 1, total, total + 1))
        self.assertEqual(self.report["boundary_caps"], sorted(limits))
        self.assertEqual(len(limits), 28)
        expected = set()
        for cap in limits:
            inside = [amount <= cap for amount in actual]
            expected.update(
                (day + 1, cap)
                for day in range(1, len(actual))
                if inside[day] and not inside[day - 1]
            )
        self.assertEqual(
            table.opportunities(table.public(self.on, True), limits), expected
        )
        self.assertEqual(len(expected), 96)
        self.assertEqual(self.report["focus_at"], [2, 6, 8, 10, 13, 15])
        self.assertEqual(self.report["tests"]["single"]["boundary"]["hit"], 3)
        self.assertEqual(
            self.report["tests"]["ignore_quantity"]["boundary"]["miss"], 13
        )

    def test_missing_observation_breaks_chain(self):
        self.assertEqual(table.opportunities([110, None, 90], [100]), set())
        self.assertEqual(table.opportunities([100, 100, 101, 100], [100]), {(4, 100)})
        s = table.score([110, 99], [110, 100], [100])
        self.assertEqual((s["hit"], s["false"], s["miss"]), (0, 1, 1))

    def test_missing_malformed_and_valid_but_stale(self):
        trials = self.report["interventions"]
        self.assertEqual(
            trials["blank"]["boundary"],
            {"due": 1248, "hit": 1130, "false": 94, "miss": 118, "wrong": 12},
        )
        self.assertEqual(trials["malformed"]["paused"], 13)
        self.assertEqual(trials["malformed"], trials["currency"])
        for name in ("blank", "malformed"):
            self.assertEqual(
                trials[name]["fallback"],
                {"carts": 52, "wrong": 0, "hit": 1248, "miss": 0, "false": 0},
            )
        self.assertEqual(
            trials["stale"]["fallback"],
            {"carts": 23, "wrong": 5, "hit": 626, "miss": 46, "false": 0},
        )
        self.assertEqual(trials["stale"]["positions"], [4, 5, 6, 9, 10, 12, 13])

    def test_pin_and_cart_consistency(self):
        with patch.object(table, "PIN", "invalid"), self.assertRaises(ValueError):
            table.frozen()
        data = table.frozen()
        data["shops"][1]["rows"][0]["carts"][1]["steps"][0] += 1
        with self.assertRaises(ValueError):
            table.analyze(data)
