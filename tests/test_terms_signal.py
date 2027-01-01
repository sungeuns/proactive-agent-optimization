"""Check recorded cart costs and independent setting transitions without running Woo."""

import hashlib
import json
import unittest

from optional.woo.terms_signal import REPORT, refresh
from tools.pack_woo import price_package


class TermsSignal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.trials = cls.data["trials"]

    def test_exact_scope_and_saved_shipping_transition(self):
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(
            self.data["plugin_sha256"], hashlib.sha256(price_package()).hexdigest()
        )
        self.assertEqual([t["amount"] for t in self.trials], [100000, 99999])
        for trial in self.trials:
            regular, discounted = trial["catalogs"]
            self.assertEqual(len(regular), 100)
            self.assertEqual(regular[-1][1:], ["UTC", 150000, 1])
            self.assertEqual(
                discounted, [*regular[:-1], [regular[-1][0], "UTC", trial["amount"], 1]]
            )
            samples = trial["samples"]
            self.assertEqual([r["step"] for r in samples], list(range(28)))
            self.assertEqual([r["catalog"] for r in samples], [0] + [1] * 26 + [0])
            prior = None
            for step, sample in enumerate(samples):
                self.assertEqual(
                    sample["settings"],
                    {"fee": 15000, "minimum": 100000, "before_coupon": step >= 22},
                )
                self.assertEqual(
                    sample["changed"],
                    prior is not None and prior["settings"] != sample["settings"],
                )
                if prior:
                    self.assertGreater(sample["observed"], prior["observed"])
                self.assertEqual(sample["until"] - sample["observed"], 30)
                prior = sample

    def test_cart_decisions_and_persisted_inbox(self):
        for trial in self.trials:
            available = trial["amount"] == 100000
            expected = {
                "always": (22, 22) if available else (26, None),
                "item_only": (1, None),
                "terms": (2, 22 if available else None),
                "lost": (1, None),
                "terms_periodic": (7, 22) if available else (8, None),
                "lost_periodic": (7, 24 if available else None),
            }
            self.assertEqual(set(trial["summary"]), set(expected))
            for lane, (count, commit) in expected.items():
                self.assertEqual(
                    trial["summary"][lane],
                    {"post_enrollment_carts": count, "recorded_step": commit},
                )
                calls = []
                inbox = []
                for sample in trial["samples"]:
                    step = sample["step"]
                    row = sample["lanes"][lane]
                    self.assertIs(
                        row["signal"],
                        step == 22 and lane in ("terms", "terms_periodic"),
                    )
                    self.assertEqual(row["reason"], refresh(lane, step, row["signal"]))
                    if row["cart"]:
                        self.assertLessEqual(
                            sample["observed"] * 1000, row["cart"]["from_ms"]
                        )
                        self.assertLess(row["cart"]["to_ms"], sample["until"] * 1000)
                        for value in ("total", "discount", "tax", "shipping"):
                            self.assertEqual(
                                row["cart"][value], sample["oracle"][value]
                            )
                        if step:
                            calls.append(step)
                    if not step:
                        self.assertEqual(row["decision"], "enroll")
                        self.assertIsNotNone(row["cart"])
                    elif step == commit:
                        self.assertEqual(row["decision"], "recorded")
                        (receipt,) = row["inbox"]
                        self.assertEqual(
                            (receipt["sku"], receipt["total"]), ("UTC", 90000)
                        )
                        self.assertTrue(
                            row["cart"]["to_ms"] // 1000
                            <= receipt["received"]
                            < row["cart"]["from_ms"] // 1000 + 3
                        )
                        inbox = [receipt]
                    else:
                        self.assertEqual(
                            row["decision"], "ineligible" if row["cart"] else "skip"
                        )
                    self.assertEqual(row["inbox"], inbox)
                    self.assertEqual(row["state"], "complete" if inbox else "active")
                self.assertEqual(len(calls), count)
                self.assertEqual(calls[0], 1)
                if lane.endswith("_periodic"):
                    self.assertEqual(
                        [i for i in calls if i not in (1, 22)],
                        list(range(4, (commit or 26) + 1, 4)),
                    )

    def test_cart_ground_truth_and_signal_loss(self):
        for trial in self.trials:
            for sample in trial["samples"]:
                quote = sample["oracle"]
                price = trial["catalogs"][sample["catalog"]][-1][2]
                fee = (
                    0
                    if price - (0 if sample["settings"]["before_coupon"] else 10000)
                    >= 100000
                    else 15000
                )
                self.assertEqual(
                    (quote["discount"], quote["tax"], quote["shipping"]),
                    (10000, 0, fee),
                )
                self.assertEqual(quote["total"], price + fee - 10000)
                self.assertEqual(
                    quote["total"] <= 100000,
                    trial["amount"] == 100000 and 22 <= sample["step"] <= 26,
                )
        for tick in range(1, 32):
            for lane in ("terms", "lost"):
                self.assertEqual(refresh(lane, tick, True), "signal")
                self.assertEqual(refresh(lane, tick, False), "item_only")
                self.assertEqual(refresh(lane + "_periodic", tick, True), "signal")
                self.assertEqual(
                    refresh(lane + "_periodic", tick, False),
                    "periodic" if tick % 4 == 0 else "item_only",
                )
