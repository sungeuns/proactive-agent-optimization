"""Verify loss recovery in the two independent WooCommerce revision trials."""

import hashlib
import json
import unittest

from optional.woo.terms_revision import LANES, REPORT
from tools.pack_woo import price_package


class TermsRevision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.trials = cls.data["trials"]

    def test_both_fixtures_and_fresh_ground_truth(self):
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(
            self.data["plugin_sha256"], hashlib.sha256(price_package()).hexdigest()
        )
        self.assertEqual([trial["amount"] for trial in self.trials], [100000, 99999])
        for trial in self.trials:
            start, sale = trial["catalogs"]
            self.assertEqual(len(start), 100)
            self.assertEqual(start[-1][1:], ["UTC", 150000, 1])
            self.assertEqual(
                sale, [*start[:-1], [start[-1][0], "UTC", trial["amount"], 1]]
            )
            samples = trial["samples"]
            self.assertEqual([s["step"] for s in samples], list(range(28)))
            for i, sample in enumerate(samples):
                if i:
                    self.assertGreater(sample["observed"], samples[i - 1]["observed"])
                self.assertEqual(sample["until"], sample["observed"] + 30)
                self.assertEqual(
                    sample["settings"],
                    {"minimum": 100000, "fee": 15000, "before_coupon": i >= 22},
                )
                self.assertEqual(sample["revision"], 1 + int(i >= 22))
                self.assertEqual(sample["catalog"], int(1 <= i <= 26))
                expected = trial["amount"] if 1 <= i <= 26 else 150000
                shipping = 15000 if expected - (10000 if i < 22 else 0) < 100000 else 0
                oracle = sample["oracle"]
                self.assertEqual(
                    (
                        oracle["total"],
                        oracle["discount"],
                        oracle["shipping"],
                        oracle["tax"],
                    ),
                    (expected + shipping - 10000, 10000, shipping, 0),
                )
                self.assertEqual(set(sample["lanes"]), set(LANES))

    def test_revision_acknowledged_only_after_cart_confirmation(self):
        for trial in self.trials:
            for lane in LANES:
                seen = None
                for i, sample in enumerate(trial["samples"]):
                    row = sample["lanes"][lane]
                    self.assertFalse(row["pulse"])
                    missing = (
                        lane == "pulse_lost"
                        or (lane == "revision_lost" and i == 22)
                        or (lane == "revision_blackout" and 22 <= i <= 26)
                    )
                    self.assertEqual(
                        row["delivered"], None if missing else sample["revision"]
                    )
                    self.assertEqual(row["confirmed_before"], seen)
                    if row["cart"]:
                        self.assertLessEqual(
                            sample["observed"] * 1000, row["cart"]["from_ms"]
                        )
                        self.assertLess(row["cart"]["to_ms"], sample["until"] * 1000)
                        for field in ("total", "shipping", "discount", "tax"):
                            self.assertEqual(
                                row["cart"][field], sample["oracle"][field]
                            )
                        if row["delivered"] is not None:
                            seen = row["delivered"]
                    self.assertEqual(row["confirmed_after"], seen)

    def test_attempts_retries_and_inbox(self):
        for trial in self.trials:
            for lane in LANES:
                retry = lane in ("revision_lost", "cart_lost")
                commit = 23 if retry and trial["amount"] == 100000 else None
                rows = [s["lanes"][lane] for s in trial["samples"]]
                self.assertEqual(
                    [i for i, r in enumerate(rows) if r["cart"]],
                    [0, 1, 23] if retry else [0, 1],
                )
                self.assertEqual(
                    [i for i, r in enumerate(rows) if r["decision"] == "dropped"],
                    [22] if lane == "cart_lost" else [],
                )
                self.assertEqual(
                    trial["summary"][lane],
                    {
                        "post_enrollment_confirmed": 1 + int(retry),
                        "dropped_responses": int(lane == "cart_lost"),
                        "recorded_step": commit,
                    },
                )
                inbox = []
                for i, r in enumerate(rows):
                    self.assertEqual(r["decision"] == "recorded", i == commit)
                    if i == commit:
                        (receipt,) = r["inbox"]
                        self.assertEqual(
                            (receipt["sku"], receipt["total"]), ("UTC", 90000)
                        )
                        self.assertLessEqual(
                            r["cart"]["to_ms"] // 1000, receipt["received"]
                        )
                        self.assertLess(
                            receipt["received"], r["cart"]["from_ms"] // 1000 + 3
                        )
                        inbox = [receipt]
                    self.assertEqual(r["inbox"], inbox)
                    self.assertEqual(r["state"], "complete" if inbox else "active")
