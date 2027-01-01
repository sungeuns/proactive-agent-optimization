"""No merchant, user profile, network or wall-clock scheduling required."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import shared_decisions as study


class SharedDecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(study.REPORT.read_bytes())
        cls.rows = cls.data["modes"]
        cls.profiles = cls.data["profiles"]
        cls.truth = [
            100000 + fee - coupon if stock and limit >= 100000 + fee - coupon else None
            for fee, coupon, stock, limit in cls.profiles
        ]

    def test_panel_and_accounting(self):
        self.assertEqual(self.data["public"], [list(x) for x in study.PUBLIC])
        self.assertEqual(len(self.rows), 16)
        self.assertEqual(
            self.profiles,
            [
                [fee, coupon, stock, n]
                for stock in (True, False)
                for fee in (0, 15000)
                for coupon in (10000, 0)
                for n in (89999, 90000, 99999, 100000, 104999, 105000, 114999, 115000)
            ],
        )
        self.assertEqual(self.truth.count(None), 48)
        for r in self.rows.values():
            self.assertEqual(len(r["totals"]), 64)
            outcomes = list(zip(self.truth, r["totals"], strict=True))
            self.assertEqual(
                r["score"],
                {
                    "quiet": sum(a is None and b is None for a, b in outcomes),
                    "unwanted": sum(a is None and b is not None for a, b in outcomes),
                    "exact": sum(a is not None and a == b for a, b in outcomes),
                    "wrong_amount": sum(
                        a is not None and b is not None and a != b for a, b in outcomes
                    ),
                    "missed": sum(a is not None and b is None for a, b in outcomes),
                },
            )
        self.assertEqual(self.rows["private"]["totals"], self.truth)
        self.assertEqual(self.rows["private"]["different_owner"], 0)

    def test_inappropriate_shared_cart(self):
        for i, (total, stock) in enumerate(
            (amount, stock)
            for stock in (True, False)
            for amount in (90000, 100000, 105000, 115000)
        ):
            r = self.rows[f"shared_{i}"]
            self.assertEqual(r["reads"], 1)
            self.assertEqual(r["different_owner"], 63)
            self.assertEqual(
                r["totals"],
                [
                    total if stock and total <= n else None
                    for _, _, _, n in self.profiles
                ],
            )
        self.assertEqual(self.rows["shared_0"]["score"]["unwanted"], 40)

    def test_context_mismatch(self):
        alternative = [115000 - fee - coupon for fee, coupon, _, _ in self.profiles]
        swapped = self.rows["swapped"]
        self.assertEqual(
            swapped["totals"],
            [
                v if in_stock and v <= n else None
                for v, (_, _, in_stock, n) in zip(
                    alternative, self.profiles, strict=True
                )
            ],
        )
        guarded = self.rows["guarded"]
        self.assertEqual(swapped["different_owner"], 64)
        self.assertEqual(guarded["rejected"], 64)
        self.assertEqual(guarded["totals"], [None] * 64)

    def test_filters(self):
        for mode, calls in (("public_floor", 56), ("known_terms", 32)):
            self.assertEqual(self.rows[mode]["reads"], calls)
            self.assertEqual(self.rows[mode]["totals"], self.truth)
        stale = self.rows["stale_terms"]
        self.assertEqual(stale["reads"], 32)
        self.assertEqual(stale["score"]["exact"], 8)
        self.assertEqual(
            stale["totals"],
            [
                value if limit >= 115000 - fee - coupon else None
                for value, (fee, coupon, _, limit) in zip(
                    self.truth, self.profiles, strict=True
                )
            ],
        )

    def test_one_failure(self):
        missing = list(self.truth)
        self.assertEqual(missing[1], 90000)
        missing[1] = None
        self.assertEqual(self.rows["one_failure"]["totals"], missing)
        self.assertEqual(self.rows["one_failure"]["reads"], 64)
        self.assertEqual(self.rows["one_retry"]["totals"], self.truth)
        self.assertEqual(self.rows["one_retry"]["reads"], 65)

    def test_faults_and_real_disk_permissions(self):
        transient = {
            "timeout",
            "other_owner",
            "old_context",
            "other_market",
            "wrong_sku",
            "superseded",
        }
        for retry, label in ((True, "with_grant"), (False, "once")):
            with TemporaryDirectory() as tmp:
                observed = study.faults(Path(tmp), retry)
            self.assertEqual(observed, self.data["faults"][label])
            self.assertEqual(len(observed), 21)
            self.assertEqual(
                {k for k, row in observed.items() if row["recovery"]},
                transient if retry else set(),
            )
            for key, row in observed.items():
                allowed = key == "healthy" or (retry and key in transient)
                self.assertEqual(row["total"], 90000 if allowed else None)
                self.assertEqual(
                    row["recovery"], "recorded" if retry and key in transient else None
                )
            self.assertEqual(observed["superseded"]["initial"], "behind")
            self.assertEqual(observed["revoke_inflight"]["initial"], "inactive")
            self.assertEqual(observed["expired_claim"]["initial"], "outside")

    def test_owner_binding_and_clock(self):
        with TemporaryDirectory() as tmp:
            pair = [
                study.Session(Path(tmp) / f"{i}.db", study.PROFILES[i]) for i in (1, 2)
            ]
            watch, peer = pair
            claim = watch.claim()
            other = peer.answer()
            self.assertEqual(other.quote, watch.answer().quote)
            self.assertEqual(watch.decide(claim, other, bound=True), "unbound")
            self.assertIsNone(watch.inbox())
            watch.now = claim.deadline
            self.assertEqual(watch.decide(claim, watch.answer(), bound=True), "outside")
            self.assertIsNone(watch.inbox())
