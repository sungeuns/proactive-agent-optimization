"""Independently score held and fresh guest carts without running WordPress."""

import hashlib
import json
import random
import unittest

from optional.woo import cohort, mixed, public_burst
from tools import cohort_report
from tools.pack_woo import price_package


class Cohort(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(cohort.REPORT.read_bytes())
        cls.after = json.loads(mixed.REPORT.read_bytes())
        cls.catalog = json.loads(public_burst.REPORT.read_bytes())["catalog"]

    def test_disposable_sessions(self):
        for data in (self.data, self.after):
            self.assertEqual((data["readers"], data["workers"]), (100, 6))
            self.assertTrue(data["bytecode"])
            self.assertEqual(
                data["plugin_sha256"], hashlib.sha256(price_package()).hexdigest()
            )
            self.assertNotIn("cart-token", json.dumps(data).lower())
        self.assertEqual(self.after["orders"], 0)
        for t in self.data["trials"]:
            self.assertEqual(t["versions"], self.after["versions"])
            self.assertEqual(t["versions"]["woocommerce"], "11.4.1")
            self.assertEqual(t["orders"], 0)
            self.assertEqual(t["enrolled"]["handles"], 100)
            self.assertGreaterEqual(t["enrolled"]["sessions"], 100)
        for t in self.data["trials"] + self.after["trials"]:
            self.assertEqual(t["verified_inboxes"], 200)

    def feed(self, row, price, before):
        ref = self.catalog[:-1] + [[self.catalog[-1][0], "UTC", price, 1]]
        digest = hashlib.sha256(json.dumps(ref, separators=(",", ":")).encode())
        view = row["feed"]
        self.assertEqual(view["rows_sha256"], digest.hexdigest())
        self.assertEqual(view["item"], ref[-1])
        self.assertEqual(
            view["terms"], {"before_coupon": before, "minimum": 100000, "fee": 15000}
        )
        self.assertGreater(row["bytes"], 2000)
        self.assertGreater(view["cpu_us"], 0)
        self.assertGreater(view["sql"], 0)
        self.assertLess(0, row["feed_us"])
        self.assertLessEqual(row["feed_us"], row["elapsed_us"])

    def queue(self, wave, rows, fresh):
        events = []
        for r in rows:
            self.assertGreaterEqual(r["started_us"], wave["feed_us"])
            self.assertLess(r["started_us"], r["returned_us"])
            self.assertLessEqual(r["returned_us"], r["done_us"])
            self.assertLessEqual(r["done_us"], wave["elapsed_us"])
            self.assertGreater(r["sql"], 0)
            self.assertGreater(r["cpu_us"], 0)
            self.assertEqual(r["dispatches"], 5 if fresh else 1)
            events.extend([(r["started_us"], 1), (r["done_us"], -1)])
        running = 0
        for _, delta in sorted(events):
            running += delta
            self.assertIn(running, range(7))
        self.assertEqual(running, 0)

    def test_fifty_six_public_reads_and_all_actual_cart_totals(self):
        self.assertEqual([t["amount"] for t in self.data["trials"]], [100000, 99999])
        for t in self.data["trials"]:
            self.assertEqual(len(t["samples"]), 28)
            for i, s in enumerate(t["samples"]):
                self.assertEqual(s["step"], i)
                self.assertEqual(s["order"], ["direct", "estimate"][:: (-1) ** i])
                price = 150000 if i in (0, 27) else t["amount"]
                net = price - 10000
                shipping = 0 if (price if i >= 22 else net) >= 100000 else 15000
                eligible = net + shipping <= 100000
                active = i <= 22 or t["amount"] == 99999
                self.feed(s["estimate"], price, i >= 22)
                self.assertIsNone(s["direct"]["feed"])
                self.assertEqual(s["direct"]["feed_us"], 0)
                for key in ("direct", "estimate"):
                    wave = s[key]
                    self.assertEqual(wave["active"], 100 * active)
                    expected = active and (key == "direct" or not i or eligible)
                    decision = (
                        "duplicate"
                        if not i
                        else "recorded"
                        if eligible
                        else "ineligible"
                    )
                    self.assertEqual(
                        wave["total"], net + shipping if expected else None
                    )
                    self.assertEqual(wave["shipping"], shipping if expected else None)
                    self.assertEqual(wave["decision"], decision if expected else None)
                    fields = (
                        "started_us",
                        "returned_us",
                        "done_us",
                        "sql",
                        "cpu_us",
                        "dispatches",
                    )
                    groups = zip(*(wave[f] for f in fields), strict=True)
                    rows = [dict(zip(fields, values, strict=True)) for values in groups]
                    self.assertEqual(len(rows), 100 * expected)
                    self.queue(wave, rows, key == "estimate" or not i)

    def test_limits_do_not_remove_any_eligible_confirmation(self):
        sizes = (1, 10, 50, 100, 100, 50, 10, 1)
        for j, (t, n) in enumerate(zip(self.after["trials"], sizes, strict=True)):
            eligible = random.Random(2016 + j).sample(range(100), n)
            self.assertEqual(t["order"], ["direct", "estimate"][:: (-1) ** j])
            self.assertEqual(t["handles"], 100)
            self.assertEqual(
                t["limits"], [100000 if i in eligible else 89000 for i in range(100)]
            )
            for step, phase in enumerate(("enrollment", "change")):
                self.feed(t[phase]["estimate"], 100000, bool(step))
                for key in ("direct", "estimate"):
                    wave = t[phase][key]
                    self.assertEqual(wave["active"], 100)
                    self.assertEqual(len(wave["slots"]), 100)
                    for i, r in enumerate(wave["slots"]):
                        if step and key == "estimate" and i not in eligible:
                            self.assertIsNone(r)
                            continue
                        self.assertEqual(r["total"], 90000 if step else 105000)
                        self.assertEqual(r["shipping"], 0 if step else 15000)
                        decision = "recorded" if i in eligible else "ineligible"
                        self.assertEqual(
                            r["decision"], decision if step else "duplicate"
                        )
                    self.queue(
                        wave, filter(None, wave["slots"]), key == "estimate" or not step
                    )

    def test_accounting_and_rendering(self):
        parts = cohort_report.payload()["costs"]
        for key, calls, sql, rest in (
            ("direct", 5100, 352314, 5900),
            ("private", 300, 23400, 1500),
            ("public", 56, 3248, 112),
        ):
            self.assertEqual(
                [parts[key][x] for x in ("calls", "sql", "dispatches")],
                [calls, sql, rest],
            )
        for key, groups in (("sql", 3), ("cpu_us", 2)):
            direct = parts["direct"][key]
            for g in range(1, 101):
                cost = parts["private"][key] + g * parts["public"][key]
                self.assertEqual(direct >= 10 * cost, g <= groups)
        self.assertEqual(cohort_report.generate(), cohort_report.OUTPUT.read_bytes())
