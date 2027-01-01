"""Replay timestamped public JSON, real Woo carts and approval races through the host."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from optional import catch_gap_shop as lab
from tools import offerwatch_catch_gap_device as device


def race(*calls):
    gate = Barrier(len(calls))

    def ready(fn):
        gate.wait(timeout=4)
        return fn()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(ready, calls))


class Host(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "checks.db"
        self.evidence = json.loads(lab.FILE.read_bytes())
        self.t = self.evidence["t"]

    def config(self, slots=(7000,), cap=100000):
        return {
            "policy": {
                "consent": True,
                "until_ms": self.t + slots[-1] + 8000,
                "grace_ms": 500,
                "reserve_ms": 5000,
                "settle_ms": 1000,
                "slots_ms": [self.t + i for i in slots],
                "visits": len(slots),
                "skus": list(lab.SKUS),
            },
            "rows": self.evidence["announced"],
            "allow_catalog": True,
            "cap": cap,
            "max_gap": 0,
        }

    def op(self, at, op, data=None):
        return device.device(self.path, op, data, clock=lambda: at)

    def start(self, **kw):
        return self.op(self.t - 3000, "start", self.config(**kw))

    def claim(self, offset):
        r = self.op(self.t + offset, "take")
        self.assertEqual(r["status"], "catalog")
        self.assertEqual(r["path"], lab.catalog.path(lab.SKUS))
        return {"ticket": r["ticket"]}

    def packet(self, ref, index):
        sample = self.evidence["rows"][index]
        return ref | {
            "products": json.loads(sample["raw"]),
            "checked_ms": sample["observed"],
        }

    def quote(self, ref, index, sku):
        cart = next(b for b in self.evidence["rows"][index]["carts"] if b["sku"] == sku)
        return (
            ref
            | {k: cart[k] for k in ("sku", "qty", "unit", "fee", "total", "on_sale")}
            | {"checked_ms": cart["end"], "stock": True}
        )

    def scan(self, ref, index):
        data = self.packet(ref, index)
        return self.op(data["checked_ms"], "scan", data)

    def test_unannounced_candidate_has_no_known_end(self):
        self.start()
        ref = self.claim(7000)
        self.assertEqual(
            self.scan(ref, 2), {"status": "checkouts", "skus": ["WX-1", "WX-4"]}
        )
        for sku, end, total in (("WX-1", self.t + 12000, 99000), ("WX-4", None, 96000)):
            checkout = self.quote(ref, 2, sku)
            at = self.evidence["rows"][2]["end"]
            result = self.op(at, "quote", checkout)
            self.assertEqual(
                result,
                {
                    "status": "verified",
                    "sku": sku,
                    "total": total,
                    "until_ms": end or self.t + 12501,
                    "announced_end_ms": end,
                },
            )
            self.assertEqual(self.op(at, "quote", checkout)["status"], "spent")
        self.assertEqual(self.op(self.t + 12501, "guard", ref)["status"], "spent")

    def test_closing_second_price_still_discounted_but_announcement_expires(self):
        self.start(slots=(12200,))
        ref = self.claim(12200)
        data = self.packet(ref, 3)
        self.assertEqual(
            {p["sku"] for p in data["products"] if p["on_sale"]}, {"WX-1", "WX-4"}
        )
        self.assertGreater(data["checked_ms"], self.evidence["announced"][0]["end_ms"])
        self.assertEqual(self.scan(ref, 3)["skus"], ["WX-4"])
        bill = self.quote(ref, 3, "WX-1")
        self.assertEqual(bill["total"], 99000)
        self.assertEqual(self.op(bill["checked_ms"], "quote", bill)["status"], "spent")
        other = self.quote(ref, 3, "WX-4")
        candidate = self.op(self.evidence["rows"][3]["end"], "quote", other)
        self.assertIsNone(candidate["announced_end_ms"])

    def test_checkout_hits_exclusive_display_boundary(self):
        self.start()
        ref = self.claim(7000)
        self.scan(ref, 2)
        bill = self.quote(ref, 2, "WX-1") | {"checked_ms": self.t + 9000}
        self.assertEqual(self.op(bill["checked_ms"], "quote", bill)["status"], "late")

    def test_late_scan_does_not_suppress_next_real_window(self):
        self.start(slots=(1000, 7000))
        ref = self.claim(1000)
        at = self.t + 3501
        data = self.packet(ref, 2) | {"checked_ms": at}
        self.assertEqual(self.op(at, "scan", data)["status"], "late")
        # A delayed first probe can no longer fit three seconds. The next
        # eligible, timely catalog read must still include the unannounced SKU.
        self.assertEqual(self.scan(self.claim(7000), 2)["skus"], ["WX-1", "WX-4"])

    def test_too_early_for_announced_sale(self):
        self.start(slots=(1000,))
        ref = self.claim(1000)
        at = self.t + 1100
        data = self.packet(ref, 2) | {"checked_ms": at}
        self.assertEqual(self.op(at, "scan", data)["skus"], ["WX-4"])

    def test_late_and_missed_slots_charged_exactly_once(self):
        self.start(slots=(1000, 7000, 15000))
        self.assertEqual(self.op(self.t + 1501, "take")["missed"], 1)
        ref = self.claim(7500)
        self.assertEqual(self.op(self.t + 7500, "next")["remaining"], 1)
        second = self.claim(15000)
        self.assertNotEqual(second, ref)
        self.assertEqual(self.op(self.t + 15000, "guard", ref)["status"], "spent")
        self.assertEqual(
            self.op(self.t + 15000, "take"),
            {"status": "spent", "remaining": 0, "claimed": 2, "missed": 1},
        )
        self.assertEqual(self.op(self.t + 23000, "guard", second)["status"], "expired")

    def test_repeated_sku_costs_one_checkout_per_enrollment(self):
        self.start(slots=(7000, 15000))
        self.assertEqual(self.scan(self.claim(7000), 2)["skus"], ["WX-1", "WX-4"])
        ref = self.claim(15000)
        at = self.t + 15100
        data = self.packet(ref, 2) | {"checked_ms": at}
        self.assertEqual(self.op(at, "scan", data)["skus"], [])

    def test_total_includes_shipping_and_cap(self):
        self.start(cap=96000)
        ref = self.claim(7000)
        self.assertEqual(self.scan(ref, 2)["skus"], ["WX-1", "WX-4"])
        at = self.evidence["rows"][2]["end"]
        self.assertEqual(
            self.op(at, "quote", self.quote(ref, 2, "WX-1"))["status"], "mismatch"
        )
        self.assertEqual(
            self.op(at, "quote", self.quote(ref, 2, "WX-4"))["status"], "verified"
        )

    def test_wrong_scope_cannot_poison_watch(self):
        self.start()
        ref = self.claim(7000)
        data = self.packet(ref, 2)
        at = data["checked_ms"]
        for mutation in (
            {"sku": "UNKNOWN"},
            {"is_password_protected": None},
            {"is_purchasable": 1},
            {"prices": {}},
            {"on_sale": "yes"},
        ):
            altered = [data["products"][0] | mutation, *data["products"][1:]]
            with self.assertRaises(ValueError):
                self.op(at, "scan", data | {"products": altered})
        self.assertEqual(self.scan(ref, 2)["skus"], ["WX-1", "WX-4"])

    def test_invalid_or_stale_scan_is_not_accepted(self):
        self.start()
        ref = self.claim(7000)
        data = self.packet(ref, 2)
        at = data["checked_ms"]
        self.assertEqual(
            self.op(at, "scan", data | {"ticket": "foreign"})["status"], "spent"
        )
        for wrong_time in (self.t + 6999, at + 1):
            self.assertEqual(
                self.op(at, "scan", data | {"checked_ms": wrong_time})["status"],
                "stale",
            )
        self.assertEqual(self.op(at + 1001, "scan", data)["status"], "stale")

    def test_failed_cart_and_stale_cart_each_consume_their_sku(self):
        self.start()
        ref = self.claim(7000)
        self.scan(ref, 2)
        at = self.evidence["rows"][2]["end"]
        wrong = self.quote(ref, 2, "WX-1") | {"stock": False}
        self.assertEqual(self.op(at, "quote", wrong)["status"], "mismatch")
        stale = self.quote(ref, 2, "WX-4")
        self.assertEqual(self.op(at + 1001, "quote", stale)["status"], "stale")
        for bill in (wrong, stale):
            self.assertEqual(
                self.op(
                    at + 1001, "quote", bill | {"stock": True, "checked_ms": at + 1001}
                )["status"],
                "spent",
            )

    def test_both_approvals_required(self):
        for field in ("consent", "allow_catalog"):
            doc = self.config()
            if field == "consent":
                doc["policy"][field] = False
            else:
                doc[field] = False
            with self.assertRaises(ValueError):
                self.op(self.t, "start", doc)
            self.assertFalse(self.path.exists())

    def test_clock_rollback_retires_ticket(self):
        self.start()
        ref = self.claim(7000)
        self.assertEqual(
            self.op(self.t + 6999, "guard", ref)["status"], "clock_rollback"
        )
        self.assertEqual(self.op(self.t + 7000, "guard", ref)["status"], "spent")
        self.assertEqual(self.op(self.t + 7000, "take")["remaining"], 0)

    def test_claim_scan_and_quote_are_consumed_once_under_race(self):
        self.start()
        results = race(*[lambda: self.op(self.t + 7000, "take")] * 4)
        self.assertCountEqual(
            [r["status"] for r in results], ["catalog", "spent", "spent", "spent"]
        )
        ref = {"ticket": next(r["ticket"] for r in results if r["status"] == "catalog")}
        scans = race(*[lambda: self.scan(ref, 2)] * 4)
        self.assertCountEqual(
            [r["status"] for r in scans], ["checkouts", "spent", "spent", "spent"]
        )
        bill = self.quote(ref, 2, "WX-4")
        quotes = race(*[lambda: self.op(bill["checked_ms"], "quote", bill)] * 4)
        self.assertCountEqual(
            [r["status"] for r in quotes], ["verified", "spent", "spent", "spent"]
        )

    def test_raced_cancel_stops_remaining_actions(self):
        self.start(slots=(7000, 15000))
        at = self.t + 7000
        out = race(lambda: self.op(at, "take"), lambda: self.op(at, "cancel"))
        self.assertEqual(out[1]["status"], "cancelled")
        self.assertIn(out[0]["status"], ("catalog", "cancelled"))
        if out[0]["status"] == "catalog":
            self.assertEqual(
                self.op(at, "guard", {"ticket": out[0]["ticket"]})["status"],
                "cancelled",
            )
        self.assertEqual(self.op(self.t + 15000, "take")["status"], "cancelled")

    def test_cart_tampering_does_not_authorize_a_discount(self):
        for i, override in enumerate(
            (
                {"on_sale": 1},
                {"stock": 1},
                {"qty": 2},
                {"total": 98000},
                {"unit": 94999, "total": 98999},
            )
        ):
            with self.subTest(i=i):
                self.path = self.path.with_name(f"bad-{i}.db")
                self.start()
                ref = self.claim(7000)
                self.scan(ref, 2)
                bill = self.quote(ref, 2, "WX-1") | override
                self.assertEqual(
                    self.op(bill["checked_ms"], "quote", bill)["status"], "mismatch"
                )
                self.assertEqual(
                    self.op(bill["checked_ms"], "quote", self.quote(ref, 2, "WX-1"))[
                        "status"
                    ],
                    "spent",
                )

    def test_invalid_cart_field_rolls_back_without_losing_pending_checkout(self):
        self.start()
        ref = self.claim(7000)
        self.scan(ref, 2)
        bill = self.quote(ref, 2, "WX-1")
        for invalid in (
            {"qty": True},
            {"currency": "EUR"},
            {"fee": -1},
            {"unit": "95000"},
            {"total": 0},
        ):
            with self.assertRaises(ValueError):
                self.op(bill["checked_ms"], "quote", bill | invalid)
        self.assertEqual(
            self.op(bill["checked_ms"], "quote", bill)["status"], "verified"
        )
