import hashlib
import json
import unittest
from unittest.mock import patch

from optional import mend_anchor as a
from tools.sale_times import Invalid


class MendAnchor(unittest.TestCase):
    def test_random_extra_reads_at_equal_cost(self):
        best = (25, 30, 33)
        self.assertEqual(a.mixed(10, 0, best), 25000)
        self.assertEqual(a.mixed(10, 3, best), 26500)
        self.assertEqual(a.mixed(10, 10, best), 30000)
        self.assertEqual(a.mixed(10, 13, best), 30900)
        self.assertEqual(a.mixed(10, 20, best), 33000)

    def test_no_backfill_or_double_announcement(self):
        days = [{} for _ in range(30)]
        days[12] = {1: 105}
        days[15] = {1: 100}
        days[16] = {1: 90}
        days[18] = {1: 95}
        days[29] = {1: 89}
        self.assertEqual(a.crossing(days, 1, 15, 12), (0, "past"))
        self.assertEqual(a.crossing(days, 1, 15, 14), (0, "missing"))
        self.assertEqual(a.crossing(days, 1, 15, 15), (1, "sent"))
        self.assertEqual(a.crossing(days, 1, 15, 18), (1 << 13, "sent"))
        days[29] = {1: 95}
        self.assertEqual(a.crossing(days, 1, 15, 18), (0, "none"))

    def test_guard_and_response_no_lookahead(self):
        bits = a.prior.bits
        self.assertEqual(a.guard(0), bits([5, 10]))
        self.assertEqual(a.guard(bits([4, 5, 12])), bits([4, 5]))
        self.assertEqual(a.guard(bits([6, 10])), bits([5, 6]))
        self.assertEqual(a.guard(bits([11, 15])), bits([5, 10]))
        for schedule in (a.guard, lambda mask: a.mend.respond(mask, 2)):
            for t in range(1, 15):
                prefix = (1 << t) - 1
                arrivals = bits([2, 8, 14])
                self.assertEqual(
                    schedule(arrivals) & prefix, schedule(arrivals & prefix) & prefix
                )

    def test_loss_is_calendar_stable_and_only_on_emissions(self):
        all_bits = (1 << 14) - 1
        dropped = a.losses("2026-11", (2, 3), 15, all_bits)
        self.assertGreater(dropped, 0)
        self.assertLess(dropped, all_bits)
        self.assertEqual(a.losses("2026-11", (2, 3), 15, all_bits ^ dropped), 0)
        self.assertEqual(a.losses("2026-11", (2, 3), 14, all_bits << 1), dropped << 1)

    def test_unobserved_anchor_does_not_shrink_denominator(self):
        catalog = {i: (2, i) for i in range(5)}
        days = [{} for _ in range(30)]
        days[15] = dict.fromkeys(catalog, 100)
        days[20] = dict.fromkeys(catalog, 70)
        d = a.measure("2026-11", catalog, days, 15)
        self.assertEqual(d["eligible"], 5)
        self.assertEqual(d["offsets"]["0"]["signals"], 1)
        row = d["offsets"]["-1"]
        self.assertEqual(row["missing"], 5)
        self.assertEqual(row["scores"]["now"]["episode"], 0)
        self.assertEqual(row["scores"]["guard"]["episode"], 5)

    def test_offline_and_same_cohort(self):
        raw = a.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), a.PIN)
        with patch.object(a, "build", side_effect=AssertionError):
            data = a.verify(json.loads(raw))
        data["months"]["2026-08"]["15"]["offsets"]["0"]["scores"]["now"]["first"] -= 1
        data["total"] = a.prior.base.totals(data["months"])
        with self.assertRaises(Invalid):
            a.verify(data)
