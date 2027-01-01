"""Prove fallback behavior from small traces, without opening any private records."""

import hashlib
import json
import unittest
from itertools import product

from optional import mail_history as h
from optional import mail_history_follow as f
from optional import mail_history_transfer as t


def costs(trace, case, name, mode="required"):
    return f.walk(trace[0], *f.entries(trace, case, mode), mode, name)


class MailHistoryFollow(unittest.TestCase):
    def test_fallback_matches_full_check_over_gaps_and_price_orderings(self):
        for initial in (950, 1200):
            for trial in product((0, 900, 1000, 1100, 1120, 1200), repeat=3):
                trace = (initial,) + (0,) * 7 + trial
                for case, mode in product(h.CASES, h.MODES):
                    eligible = h.walk(trace, case, mode)[0]
                    expected = eligible[0] if eligible else 0
                    for name in ("fallback", "public", "daily"):
                        record = costs(trace, case, name, mode)
                        self.assertEqual(record[-1], expected)
                        if name == "public":
                            self.assertEqual(record[0], int(expected > 0))
                            self.assertEqual(record[1:5], (0, 0, 0, 0))

    def test_dormant_watch_is_not_checked_when_the_eligible_range_does_not_grow(self):
        trace = (600,) * 17
        self.assertEqual(costs(trace, "switch", "trim")[0], 0)
        self.assertEqual(costs(trace, "switch", "reset")[0], 1)
        self.assertEqual(costs(trace, "switch", "public")[0], 0)
        self.assertEqual(costs(trace, "switch", "daily")[0], 16)

    def test_rise_into_shipping_band_requires_fallback(self):
        trace = (1200, 1100, 1120)
        self.assertEqual(costs(trace, "fixed", "trim")[-1], 0)
        self.assertEqual(costs(trace, "fixed", "fallback")[-1], 16)
        self.assertEqual(costs(trace, "fixed", "public")[-1], 16)
        self.assertEqual(costs(trace, "fixed", "public")[5], 2)

    def test_unobserved_conditions_cost_a_direct_check(self):
        trace = (1000,) * 9 + (0, 0, 1000)
        trim = costs(trace, "switch", "trim")
        self.assertEqual((trim[0], trim[1], trim[-1]), (3, 2, 25))
        self.assertEqual(costs(trace, "switch", "public")[:2], (1, 0))

    def test_delayed_terms_miss_a_brief_change(self):
        trace = (1000,) * 10 + (0, 1000)
        self.assertEqual(costs(trace, "brief", "public")[-1], 23)
        self.assertEqual(costs(trace, "brief", "slow")[-1], 0)
        self.assertEqual(costs(trace, "brief", "frozen")[-1], 0)
        # The 1000 starting price already leaves a second achievable range above
        # the product target. A delayed rule still wins via the unconditional fallback.
        self.assertEqual(costs(trace, "brief", "late")[-1], 23)
        other = (1120,) * 9 + (1000, 0, 1000)
        self.assertEqual(costs(other, "brief", "fallback")[-1], 23)
        self.assertEqual(costs(other, "brief", "late")[-1], 0)

    def test_lost_one_shot_and_explicit_recovery(self):
        trace = (600,) + (500,) * 16
        self.assertEqual(costs(trace, "fixed", "fallback")[-1], 15)
        lost = costs(trace, "fixed", "lost")
        self.assertEqual((lost[3], lost[4], lost[-1]), (1, 1, 0))
        self.assertEqual(costs(trace, "fixed", "weekly")[-1], 21)

    def test_rescaled_prices_are_rounded_half_up(self):
        slots = [{"a": {"x": 3, "y": 2}}, {"a": {"y": 3}}] + [{}] * 15
        rows = t.paths(slots, 2000)
        self.assertEqual(rows, {(2, 0) + (0,) * 15: 1, (1, 2) + (0,) * 15: 1})

    def test_public_aggregates(self):
        raw = f.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "ad7768de404c2371976884e624d2ab34a335a4e59664a112b25d4bae9a7b663a",
        )
        data = json.loads(raw)
        f.verify(data)
        self.assertEqual(
            len([a for m in data.values() for c in m.values() for a in c["results"]]),
            300,
        )
        for m in data.values():
            for case in m.values():
                group = case["results"]
                for metric in ("first", "found"):
                    self.assertEqual(group["reset"][metric], group["trim"][metric])
                self.assertGreaterEqual(
                    group["reset"]["checks"], group["trim"]["checks"]
                )
        r = data["2026-07"]["required-switch"]["results"]
        self.assertEqual(r["trim"]["checks"], 36023)
        self.assertEqual(r["public"]["product_updates"], 99564)
        r["fallback"]["first"] -= 1
        with self.assertRaises(ValueError):
            f.verify(data)

    def test_new_month(self):
        raw = t.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "336359ac4f750cba5b7bc3eb4ff9bb6de5a6041b54d523629df6ccd531fa3439",
        )
        data = json.loads(raw)
        t.verify(data)
        x = data["2026-06"]["cases"]["switch"]
        self.assertEqual(x["one"]["eligible"], 17213)
        self.assertEqual(x["one"]["results"]["target"]["found"], 14380)
        self.assertEqual(x["follow"]["results"]["trim"]["found"], 17103)
        self.assertEqual(data["6h"]["enrolled"], 1271)
        self.assertEqual(data["24h"]["scale"], 1946000)
        x["one"]["first_bound"] = 0
        with self.assertRaises(ValueError):
            t.verify(data)
