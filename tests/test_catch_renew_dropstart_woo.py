"""Cart evidence and schedule semantics without starting PHP or a store."""

import json
import subprocess
import sys
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_dropstart_woo as lab
from optional import catch_renew_dropstart_woo_check as check


class ScheduledCart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = check.frozen()
        cls.summary = check.audit(cls.doc)
        cls.steps = cls.doc["steps"]

    def test_cli_offline(self):
        text = subprocess.check_output(
            [sys.executable, "-B", "-S", "-m", "optional.catch_renew_dropstart_woo"],
            cwd=lab.ROOT,
        )
        self.assertEqual(json.loads(text), self.summary)
        with patch.object(check, "PIN", "0" * 64), self.assertRaises(ValueError):
            check.frozen()

    def test_boundaries(self):
        count = Counter()
        for step in self.steps:
            p = step["period"]
            when = [p["open"] - 1, p["open"], p["close"] - 1, p["close"]]
            active = p["price"] + p["fee"] if p["stock"] else None
            self.assertEqual(
                [check.amount(p, t) for t in when], [120000, active, active, 120000]
            )
            for q in step["quotes"]:
                if q["at"] == p["open"]:
                    self.assertEqual(q["amount"], active)
                    count["open"] += 1
                if q["at"] == p["close"]:
                    self.assertEqual(q["amount"], 120000)
                    count["close"] += 1
        self.assertEqual(count, {"open": 3, "close": 4})

    def test_actual_baskets(self):
        self.assertEqual(self.doc["initial"]["amount"], 120000)
        self.assertEqual(
            self.summary["scheduled_cart_phases"],
            {"before": 13, "during": 21, "after": 14},
        )
        self.assertEqual(self.summary["guest_carts_including_baseline"], 49)
        self.assertEqual(self.summary["php_ms_min_median_max"], [8, 15, 25])
        for i, row in enumerate(self.steps[:8]):
            p = row["period"]
            quotes = row["quotes"]
            self.assertIn("120,000", p["html"])
            active = [q for q in quotes if p["open"] <= q["begin"] < p["close"]]
            target = [95000, 110000, 110001, None][i % 4]
            self.assertEqual([q["amount"] for q in active], [target, target])
            for q in quotes:
                self.assertEqual(q["status"], 400 if q["amount"] is None else 201)
                if q not in active:
                    self.assertEqual(q["amount"], 120000)

    def test_replacement_does_not_revive(self):
        a, b, c, d = self.steps[8:]
        for x in (b, c):
            self.assertEqual(x["method"], "replace")
            for k in ("open", "close"):
                self.assertEqual(x["period"][k], a["period"][k])
        self.assertEqual(
            [x["quotes"][0]["amount"] for x in (a, b, c, d)],
            [96000, 99500, None, 120000],
        )
        self.assertLess(d["quotes"][-1]["end"], a["period"]["close"])
        self.assertEqual(
            [q["amount"] for q in d["quotes"]], [120000, 100000, 100000, 120000, 120000]
        )

    def test_crossing_during_call(self):
        pairs = Counter()
        for row in self.steps:
            p = row["period"]
            for q in row["quotes"]:
                if q["begin"] < p["open"] <= q["end"]:
                    pairs["before", q["amount"]] += 1
                if q["begin"] < p["close"] <= q["end"]:
                    pairs["during", q["amount"]] += 1
        self.assertEqual(
            pairs,
            {
                ("before", 120000): 4,
                ("during", 95000): 1,
                ("during", 110000): 1,
                ("during", 110001): 1,
                ("during", None): 1,
            },
        )
        self.assertEqual(self.summary["checks"]["false_if_displayed"], 2)
        self.assertEqual(self.summary["checks"]["missed_if_trusted"], 2)

    def test_invalid_requests_never_reach_worker(self):
        merchant = lab.Merchant(None)
        with patch.object(merchant, "_send") as send:
            for i, invalid in enumerate(
                (
                    [94999, 120001, True],
                    [2, None, True],
                    [-1, 25001, True],
                    [-1, 86400001, True],
                    [0, 86400001, True],
                )
            ):
                for val in invalid:
                    args = [100000, 1, 0, 0, 10]
                    args[i] = val
                    with self.assertRaises(ValueError):
                        merchant.arm(*args)
            for a, b in ((0, 10), (100, 100), (40, 39), (10, 86400011), (1, 10)):
                with self.assertRaises(ValueError):
                    merchant.replace(105000, 1, 0, a, b)
            send.assert_not_called()

    def test_reject_wrong_clock_fee_or_version(self):
        for i, key, value in (
            (0, "at", 0),
            (1, "amount", 105000),
            (3, "status", 201),
            (9, "version", 9),
        ):
            doc = deepcopy(self.doc)
            doc["steps"][i]["quotes"][0 if i == 9 else 2][key] = value
            with self.assertRaises(ValueError):
                check.audit(doc)
        doc = deepcopy(self.doc)
        doc["steps"][9]["period"]["open"] += 1
        with self.assertRaises(ValueError):
            check.audit(doc)
