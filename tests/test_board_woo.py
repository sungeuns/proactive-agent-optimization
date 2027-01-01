"""Recompute public seller-board observations. No installation or network needed."""

import json
import unittest
from copy import deepcopy

from optional.board_woo import (
    KEY,
    PHASES,
    REPORT,
    SAMPLE,
    SHIPPING,
    WIDTHS,
    fingerprint,
    grade,
)


class BoardWoo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.summary = grade(cls.data)
        cls.phases = cls.data["phases"]

    def test_all_vectors_and_delivery_totals(self):
        stats = self.summary["phases"]
        self.assertEqual(
            [stats[p]["priced"] for p in PHASES], [100, 100, 100, 100, 97, 97, 97]
        )
        self.assertEqual(
            [stats[p]["at_limit"] for p in PHASES], [0, 2, 31, 62, 60, 60, 56]
        )
        self.assertEqual(
            [stats[p]["over_60s"] for p in PHASES], [0, 2, 31, 62, 60, 56, 56]
        )
        self.assertEqual([stats[p]["changed"] for p in PHASES], [0, 3, 97, 82, 3, 4, 4])
        self.assertEqual(sum(s["guest_checks"] for s in stats.values()), 604)
        self.assertEqual(sum(s["ready_carts"] for s in stats.values()), 598)

    def test_real_public_arrays_are_reusable(self):
        for name, path in (("base", SAMPLE), ("shipping", SHIPPING)):
            stored = json.loads(path.read_bytes())
            phase = self.phases[name]
            self.assertEqual(stored, phase["products"])
            self.assertEqual(len(stored), 100)
            self.assertEqual(len({p["sku"] for p in stored}), 100)
            for product in stored:
                quote = product["extensions"][KEY]
                self.assertEqual(quote["check"], phase["check"])
                self.assertEqual(product["prices"]["price"], str(quote["unit"]))
                self.assertEqual(quote["total"], quote["unit"] + quote["shipping"])
                self.assertGreater(quote["until"], quote["read"])
                self.assertTrue(
                    product["permalink"].startswith(
                        "http://offerwatch.invalid/product/"
                    )
                )

    def test_fixed_catalog_query_budget_and_signatures(self):
        requests = 0
        for phase, info in self.phases.items():
            calls = info["scans"]
            self.assertEqual(
                set(calls), {"include100"} if phase == "closing" else set(WIDTHS)
            )
            for mode, scan in calls.items():
                self.assertEqual(scan["signature"], fingerprint(info["products"]))
                self.assertEqual(len(scan["calls"]) * WIDTHS[mode], 100)
                requests += len(scan["calls"])
        self.assertEqual(requests, 1267)

    def test_shipping_only_does_not_change_unit_or_schedule(self):
        before = {x["id"]: x for x in self.phases["broad"]["products"]}
        joined = 0
        for entry in self.phases["shipping"]["products"]:
            old = before[entry["id"]]
            self.assertEqual(
                {k: v for k, v in old.items() if k != "extensions"},
                {k: v for k, v in entry.items() if k != "extensions"},
            )
            p, q = old["extensions"][KEY], entry["extensions"][KEY]
            for k in ("unit", "until", "sale_from", "sale_end"):
                self.assertEqual(p[k], q[k])
            self.assertEqual(p["total"] - q["total"], 1000 if q["unit"] < 100000 else 0)
            joined += q["total"] <= 100000 < p["total"]
        self.assertEqual(joined, 31)

    def test_early_and_late_cutoff(self):
        close = self.phases["closing"]
        end = close["write"]["end"]
        after = {p["id"]: p for p in self.phases["expired"]["products"]}
        for row in close["products"]:
            if row["id"] in close["write"]["saved"]:
                early = row["extensions"][KEY]
                late = after[row["id"]]["extensions"][KEY]
                self.assertEqual(early["until"], end)
                self.assertLessEqual(early["total"], 100000)
                self.assertGreater(late["total"], 100000)
                self.assertEqual(late["sale_end"], 0)
            elif not row["is_in_stock"]:
                self.assertFalse(row["extensions"][KEY])

    def test_tampering_and_stale_joins_fail(self):
        for case in (
            "duplicate",
            "quote",
            "check",
            "cart",
            "links",
            "summary",
            "time",
            "deadline",
        ):
            data = deepcopy(self.data)
            row = data["phases"]["shipping"]
            scan = row["scans"]["single"]
            if case == "duplicate":
                row["products"][0] = row["products"][1]
            elif case == "quote":
                row["products"][0]["extensions"][KEY]["shipping"] += 1
            elif case == "check":
                row["products"][0]["extensions"][KEY]["check"] = "a" * 32
            elif case == "cart":
                row["carts"][0]["total"] += 1
            elif case == "links":
                scan["links"] = 0
            elif case == "summary":
                scan["signature"] = "stale"
            elif case == "time":
                scan["calls"][0][2] *= 2
            else:
                close = data["phases"]["closing"]
                close["cart_end_ms"] = close["write"]["end"] * 1000
            with self.subTest(case=case), self.assertRaises(ValueError):
                grade(data)
