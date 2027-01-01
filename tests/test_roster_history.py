import json
import unittest
from datetime import date

from optional import roster_history as m

START = date(2026, 12, 1)
KEY = ("1", "2", "3")


def offer(ids, *, begin=0, end=12, amount="5"):
    items = [{"itemcode": k, "minqty": "1.000", "discountedprice": amount} for k in ids]
    raw = json.dumps({"promotionitem": items})
    return (
        m.h.a.c.Offer(START + begin * m.DAY, START + end * m.DAY, raw.encode()),
        m.Capture.decode(raw),
    )


def panel(ids, **kw):
    return m.Panel({KEY[:2]}, {KEY: offer(ids, **kw)})


def one(before, after):
    a = m.replay({START: before, START + m.DAY: after})["first"]["1"]
    m.validate_row(a)
    return a


class Roster(unittest.TestCase):
    def test_all_nonempty_transitions_four_members(self):
        sets = [{str(i) for i in range(4) if k & (1 << i)} for k in range(1, 16)]
        for x in sets:
            for y in sets:
                c = one(panel(x), panel(y))["same_start"]
                self.assertEqual(c["removed"], len(x - y))
                self.assertEqual(c["added"], len(y - x))
                self.assertEqual(c["unchanged"], x == y)
                self.assertEqual(c["both"], bool(x - y) and bool(y - x))
                self.assertEqual(c["same_size_replaced"], x != y and len(x) == len(y))
                self.assertEqual(c["disjoint"], not x & y)
                self.assertEqual(c["readable"], len(x & y))

    def test_later_registration_does_not_rewrite_first(self):
        days = {
            START: panel(["1", "2"]),
            START + m.DAY: panel(["2"]),
            START + 2 * m.DAY: panel(["2", "3"]),
        }
        rows = m.replay(days)
        first = rows["first"]["1"]
        self.assertEqual(first["registered"], 1)
        self.assertEqual(first["same_start"]["removed"], 1)
        self.assertEqual(first["same_start"]["added"], 0)
        self.assertEqual(rows["daily"]["1"]["same_start"]["added"], 1)

    def test_no_fill_and_deadline_precedence(self):
        a = panel(["1"])
        b = panel(["2"])
        self.assertEqual(one(a, m.Panel(set(), {}))["status"]["missing_branch"], 1)
        self.assertEqual(one(a, m.Panel({KEY[:2]}, {}))["status"]["not_observed"], 1)
        self.assertEqual(one(a, panel(["2"], begin=1))["status"]["new_start"], 1)
        self.assertEqual(one(a, panel(["2"], begin=2))["status"]["not_live"], 1)
        self.assertEqual(one(panel(["1"], end=1), b)["status"]["ended"], 1)
        r = m.replay({START: a, START + 3 * m.DAY: b})["first"]
        self.assertEqual(r["1"]["status"]["missing_day"], 1)
        self.assertEqual(r["3"]["same_start"]["removed_only"], 0)
        self.assertEqual(r["3"]["same_start"]["both"], 1)
        self.assertEqual(r["7"]["status"]["after_panel"], 1)

    def test_membership_does_not_determine_the_amount(self):
        c = one(panel(["007"]), panel(["007"], amount="6"))["same_start"]
        self.assertEqual(c["price_changed"], 1)
        self.assertEqual(c["term_only"], 1)
        self.assertEqual(c["list_bytes"], 0)
        self.assertEqual(c["terms_bytes"], 7)
        self.assertEqual(c["adaptive_32"], 7)
        self.assertIsNone(m.Capture.decode('{"itemcode": "123", "itemcode": "a"}'))

    def test_eligibility_not_assumed_when_amount_cannot_be_read(self):
        c = one(panel(["007"]), panel(["007"], amount="0"))["same_start"]
        self.assertEqual(c["unchanged"], 1)
        self.assertEqual(c["readable"], 0)
        self.assertEqual(c["price_changed"], 0)

    def test_patches_and_cache_costs(self):
        long = [str(1000 + i) for i in range(30)]
        c = one(panel(long), panel(long + ["1234"]))
        x = m.costs(c)
        # Only the new ID and two array boundaries appear in the patch.
        self.assertEqual(x["32"]["adaptive"], 32 + 1 + len('[[],["1234"]]'))
        self.assertEqual(x["32"]["adaptive_full"], 32 + x["32"]["repeat"])
        x = m.costs(one(panel(["1"]), panel(long)))
        # Choose based on the old known body, even when the new list is long.
        self.assertEqual(x["32"]["adaptive"], x["32"]["repeat"])

    def test_frozen_source_counts_and_consistency(self):
        data = m.load()
        r = m.combine(data, "daily")
        self.assertEqual(r["status"]["same_start"], 185013)
        self.assertEqual(r["same_start"]["removed"], 4555)
        self.assertEqual(r["same_start"]["price_changed"], 14)
        self.assertEqual(m.costs(r)["32"]["adaptive"], 4709497)
        self.assertEqual(m.combine(data, "same_day")["same_start"]["unchanged"], 16990)
        data["sellers"]["bareket"]["first"]["1"]["same_start"]["added"] += 1
        with self.assertRaises(ValueError):
            m.check(data)
