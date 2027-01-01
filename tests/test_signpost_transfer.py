"""Verify cache boundaries, host separation, discovery failures and the saved replay."""

import unittest
from fractions import Fraction
from itertools import product

from optional import signpost_transfer as study


class SignpostTransfer(unittest.TestCase):
    def test_lazy_expiry_is_not_sliding(self):
        end = study.SIGNUP
        events = [end - 12, end - 12, end - 8, end - 6, end - 3]
        self.assertEqual(study.misses(events, 6, False), (2, 0))
        self.assertEqual(study.misses(events, 6, True), (3, 1))
        self.assertEqual(study.misses(events, 13, True), (1, 0))
        with self.assertRaises(ValueError):
            study.misses([], 0, True)

    def test_registered_owners_distinct_from_all_visitors(self):
        logs = {1: [0, 3600], 2: [0], 3: [study.SIGNUP - 1]}
        active = {1: [1, 5], 3: [1]}
        r = study.demand(logs, active)
        self.assertEqual((r["views"], r["visitors"], r["enrolling_views"]), (4, 3, 3))
        self.assertEqual((r["owners"], r["items"], r["reads"]), (2, 3, 6))
        self.assertEqual(
            r["ttl"]["24"],
            {
                "eager_owner": 4,
                "eager_owner_signup": 1,
                "eager_shared": 2,
                "eager_shared_signup": 0,
                "active_owner": 3,
                "active_item": 4,
                "active_shared": 2,
            },
        )

    def test_optional_product_lookups_never_combine_buyers(self):
        r = study.demand(
            {1: [0], 2: [0], 3: [0]}, {1: [1] * 51, 2: [1] * 49, 3: [1] * 50}
        )
        self.assertEqual(r["items"], 150)
        self.assertEqual(r["batches50"], 4)
        self.assertEqual(study.calls(r)["public_plus_item50"], 5)

    def test_no_metadata_overhead_and_symmetric_direct_poll(self):
        d = study.load()
        for rate in study.RATES:
            for _, row, c in study.rows(d, rate):
                for fallback, common, retry in product(
                    study.FALLBACKS, (False, True), (False, True)
                ):
                    baseline = study.booth.costs(c, "inline", fallback)
                    outage = Fraction(1, 100)
                    costs = study.costs(
                        c,
                        row["owners"],
                        fallback=fallback,
                        common=common,
                        retry=retry,
                        outage=outage,
                    )
                    discovery = row["owners"] * (1 + int(retry))
                    self.assertEqual(
                        costs["poll"], baseline["poll"] + common * discovery
                    )
                    self.assertEqual(
                        costs["publish"],
                        (baseline["poll"] + 99 * baseline["publish"]) / 100 + discovery,
                    )
                    self.assertEqual(
                        costs["slack"], costs["poll"] - 10 * costs["publish"]
                    )
                    self.assertEqual(costs["budget"] >= discovery, costs["slack"] >= 0)
                self.assertEqual(
                    study.costs(c, 0)["publish"],
                    study.booth.costs(c, "inline")["publish"],
                )

    def test_outage_and_expiry_thresholds_every_window(self):
        d = study.load()
        for r in study.RATES:
            trials = list(study.rows(d, r))
            for f, b, key in product(
                study.FALLBACKS,
                (False, True),
                ("public", "active_shared_24", "eager_shared_168"),
            ):
                limits = study.limits(trials, key, f, b)
                fraction = limits["outage"]
                if fraction is None:
                    self.assertLess(limits["passed"], 5)
                    continue
                gaps = []
                for _, row, c in trials:
                    gap = study.costs(
                        c, study.calls(row)[key], fallback=f, common=b, outage=fraction
                    )["slack"]
                    gaps.append(gap)
                self.assertEqual(min(gaps), 0)
                copies = limits["copies"]
                for n, valid in ((copies, True), (copies + 1, False)):
                    self.assertEqual(
                        all(
                            study.costs(
                                c, n * study.calls(row)[key], fallback=f, common=b
                            )["slack"]
                            >= 0
                            for _, row, c in trials
                        ),
                        valid,
                    )

    def test_fixed_first_ten_day_counts_and_registration_cost(self):
        d = study.load()
        for rate, views, visitors, owners, passes in (
            (10, 24083, 13212, 505, (1, 1)),
            (100, 244856, 134005, 5107, (3, 4)),
        ):
            trials = list(study.rows(d, rate))
            self.assertEqual(
                tuple(
                    sum(row[k] for _, row, _ in trials)
                    for k in ("views", "visitors", "owners")
                ),
                (views, visitors, owners),
            )
            self.assertEqual(
                tuple(
                    study.limits(trials, "owner", common=b)["passed"]
                    for b in (False, True)
                ),
                passes,
            )
            self.assertEqual(study.limits(trials, "eager_owner_720")["passed"], 0)
            self.assertEqual(study.limits(trials, "public", fallback=1)["passed"], 0)
            self.assertEqual(
                study.limits(trials, "active_shared_168", fallback=0.1)["all_retried"],
                5,
            )
