import json
import unittest
from datetime import date

from optional import agenda_history as a


class TimetableTest(unittest.TestCase):
    model = ((500, 1500), (600, 1200), [(500, 900)] * 7, [0, 1])

    def test_two_small_cuts_use_up_budget(self):
        w = a.fuel.Week((0, 100, 200, 300), (1000, 999, 998, 980), 980, 300)
        p, count, _ = a.choose(w, [], 0, self.model)
        self.assertEqual(count, 3)
        for policy in ("appointment", "any_change", "next_only"):
            self.assertEqual(a.outcome(w, p[policy], 2, a.WEEK)[:3], (2, 1, 0))
        self.assertEqual(a.outcome(w, p["appointment_price"], 2, a.WEEK)[:3], (1, 1, 1))

    def test_next_hint_can_skip_redundant_probe(self):
        w = a.fuel.Week((0, 100, 130, 400), (1000, 999, 998, 980), 980, 400)
        p, _, _ = a.choose(w, [], 0, self.model)
        self.assertEqual(p["next_only"], [160, 460])
        self.assertEqual(a.outcome(w, p["appointment"], 2, a.WEEK)[2], 0)
        self.assertEqual(a.outcome(w, p["next_only"], 2, a.WEEK)[2], 1)

    def test_early_retry_and_time_boundaries(self):
        w = a.fuel.Week((0, 1000), (1000, 980), 980, 1000)
        p, _, _ = a.choose(w, [], 0, self.model)
        self.assertEqual(a.outcome(w, p["retry"], 2, a.WEEK)[:6], (2, 1, 1, 0, 0, 1))
        self.assertEqual(a.outcome(w, [1884], 1, a.WEEK)[5], 1)
        self.assertEqual(a.outcome(w, [1885], 1, a.WEEK)[5], 0)
        self.assertEqual(a.outcome(w, [0, a.WEEK - 15], 2, a.WEEK)[0], 0)

    def test_stale_price_and_supply_reopening(self):
        w = a.fuel.Week((0, 200, 275, 900), (1000, 980, None, 975), 980, 200)
        self.assertEqual(a.cuts(w.times, w.totals), [200, 900])
        self.assertEqual(a.outcome(w, [260, 960], 2, 275)[:4], (1, 1, 0, 1))
        self.assertEqual(a.outcome(w, [960], 1, 275)[2:], (1, 0, 0, 1, 1, 0))

    def test_history_has_no_current_or_future_week(self):
        w = a.fuel.Week((0,), (1000,), 980, None)
        p, _, n = a.choose(
            w, [-8 * a.WEEK - 1, -8 * a.WEEK, -1, 0, 1, 2, 3], 0, self.model
        )
        reference = a.choose(w, [-8 * a.WEEK, -1], 0, self.model)
        self.assertEqual(n, 2)
        self.assertEqual(p["store"], reference[0]["store"])
        self.assertEqual(p["day_store"], [])

    def test_greedy_removes_covered_and_breaks_ties_early(self):
        self.assertEqual(a.peaks([1, 59, 2101], a.DAY, (10, 20)), (60, 2160))
        self.assertEqual(a.peaks([61, 121, 2001, 2010], a.DAY, (10, 20)), (180, 2040))
        self.assertEqual(a.threshold(2, 19), None)
        self.assertEqual(a.threshold(2, 20), 1)
        self.assertEqual(a.threshold(2, 38), 0.5)


class BulletinTest(unittest.TestCase):
    def test_unambiguous_positive_single_only(self):
        row = {
            "promotionitems": json.dumps({"item": {"itemcode": "01"}}),
            "minqty": "1",
            "discountedprice": "3.1",
        }
        self.assertEqual(a.unit_prices(row), {"01": (310, "promotion")})
        for x in ("", "bad", "0", "0.099", "NaN"):
            self.assertEqual(a.unit_prices(dict(row, discountedprice=x)), {})
        line = {"itemcode": "02", "minqty": "1", "discountedprice": "4.19"}
        row["promotionitems"] = json.dumps(
            {"promotionitem": [line, dict(line, itemcode="03", minqty="2")]}
        )
        self.assertEqual(a.unit_prices(row), {"02": (419, "item")})
        row["promotionitems"] = json.dumps(
            {"promotionitem": [line, dict(line, discountedprice="4.20")]}
        )
        self.assertEqual(a.unit_prices(row), {})

    def test_absence_is_not_cancellation(self):
        k = ("chain", "store", "id")
        original = a.promos.c.Offer(a.OCT5, date(2026, 10, 20), b"a")

        def notice(d):
            return a.promos.Snapshot(date(2026, 10, d), offers={k: original}), {
                (k, "item"): (100, "item")
            }

        before, mid, after = map(notice, (3, 4, 10))
        mid[0].offers.clear()
        mid[1].clear()
        cohort = a.compare(before, mid, after)["all"]
        self.assertEqual(cohort["matching"]["lost_by_filter"], 1)
        after[0].offers[k] = a.promos.c.Offer(date(2026, 10, 6), original.end, b"a")
        self.assertEqual(a.status((k, "item"), before, after), "later")
        after[0].blocked.add(k)
        self.assertEqual(a.status((k, "item"), before, after), "blocked")

    def test_alternate_id_is_not_a_confirmed_match(self):
        k = ("chain", "store", "initial")
        other = k[:2] + ("new",)
        offer = a.promos.c.Offer(a.OCT5, date(2026, 10, 20), b"a")

        def notice(d, key):
            return a.promos.Snapshot(date(2026, 10, d), offers={key: offer}), {
                (key, "item"): (100, "item")
            }

        cohort = a.compare(notice(3, k), notice(4, k), notice(10, other))["all"]
        self.assertEqual(cohort["matching"]["same_value_other_id"], 1)
        self.assertEqual(cohort["oct10"]["unobserved"], 1)
        self.assertEqual(cohort["oct10"]["identical"], 0)

    def test_reject_mixed_denominators(self):
        r = json.loads(a.OUT.read_text())
        r["bulletins"]["reverse"]["oct3_nested"] = r["bulletins"]["reverse"]["items"]
        with self.assertRaises(ValueError):
            a.verify(r)

    def test_saved_result_and_mutation(self):
        r = json.loads(a.OUT.read_text())
        a.verify(r)
        self.assertEqual(r["total"]["counts"]["opportunities"], 19537)
        self.assertEqual(r["bulletins"]["all"]["items"], 280)
        self.assertEqual(r["total"]["budgets"]["2"]["appointment"]["minute15"], 15478)
        r["fuel"]["2025-12-01"]["budgets"]["2"]["next_only"]["used"] += 1
        with self.assertRaises(ValueError):
            a.verify(r)
