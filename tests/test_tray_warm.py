"""Check the warmed CLI comparison without running WordPress."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from statistics import median

from optional import tray_warm as warm


class WarmTrays(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = warm.OUT.read_bytes()
        if sha256(raw).hexdigest() != warm.PIN:
            raise AssertionError("Unexpected warmed-cart archive")
        cls.data = json.loads(raw)

    def test_balanced_crossover_and_single_item_charges(self):
        self.assertEqual(self.data["sessions"], [0, 0, 0])
        self.assertEqual(self.data["orders"], 0)
        for order in ("forward", "reverse"):
            x = self.data[order]
            self.assertEqual(x["uniqueGuests"], 25 * (1 + 6 * 3))
            self.assertEqual(
                len({tuple(r["width"] for r in row) for row in x["trials"]}), 6
            )
            for position in range(3):
                self.assertEqual(
                    Counter(row[position]["calls"] for row in x["trials"]),
                    {1: 2, 5: 2, 25: 2},
                )
            rows = x["preload"]["rows"]
            self.assertEqual(len({sku for sku, _, _ in rows}), 25)
            self.assertEqual({int(t) - int(p) for _, p, t in rows}, {3000})
        self.assertEqual(
            self.data["forward"]["preload"]["rows"],
            self.data["reverse"]["preload"]["rows"][::-1],
        )

    def test_compare_within_each_pair_without_preload(self):
        results = warm.check(self.data)
        pairs = []
        for order in ("forward", "reverse"):
            for trial in self.data[order]["trials"]:
                one, five, all_items = sorted(trial, key=lambda x: x["width"])
                self.assertEqual(
                    [one["calls"], five["calls"], all_items["calls"]], [25, 5, 1]
                )
                pairs.append(one["ns"] / all_items["ns"])
        self.assertEqual(len(pairs), 12)
        self.assertEqual(round(median(pairs), 3), results[25]["speedup"][1])
        self.assertEqual(results[25]["speedup"], [1.131, 1.328, 1.416])
        self.assertEqual(results[25]["atLeast10x"], 0)
        self.assertEqual(results[1]["sql"], [350, 400])
        self.assertEqual(results[25]["sql"], [158, 158])
        copy = deepcopy(self.data)
        copy["forward"]["preload"]["ns"] *= 100
        self.assertEqual(warm.check(copy), results)

    def test_invalid_session_amount_order_and_denominators_are_rejected(self):
        for key, bad in [("sessions", [0, 1, 0]), ("orders", 1), ("source", "")]:
            with self.assertRaises(ValueError):
                warm.check(self.data | {key: bad})
        data = deepcopy(self.data)
        data["reverse"]["uniqueGuests"] -= 1
        with self.assertRaises(ValueError):
            warm.check(data)
        data = deepcopy(self.data)
        data["forward"]["preload"]["rows"][0][2] = "97000"
        with self.assertRaises(ValueError):
            warm.check(data)
        data = deepcopy(self.data)
        trials = data["forward"]["trials"]
        trials[-1] = trials[0]
        with self.assertRaises(ValueError):
            warm.check(data)
        for k in ("ns", "sql", "calls", "width"):
            data = deepcopy(self.data)
            data["reverse"]["trials"][0][0][k] = 0
            with self.assertRaises(ValueError):
                warm.check(data)
