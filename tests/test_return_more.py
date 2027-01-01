import json
import unittest
from datetime import date

from optional import return_more as m


def phase(day, end):
    offer = m.c.Offer(date(2026, 10, 1), date(2026, 10, end), b"terms")
    return m.h.Snapshot(
        date(2026, 10, day), 2, {("1", str(i), "A"): offer for i in range(2)}
    )


class ReturnMoreTests(unittest.TestCase):
    def test_two_observations_do_not_produce_miss_counts(self):
        result = m.two(phase(10, 24), phase(16, 23))
        self.assertEqual(result["linked"], 2)
        self.assertEqual(result["changed_campaigns"], 1)
        self.assertEqual(result["whole_days"]["7d_exclude"], {"gained": 0, "lost": 2})
        self.assertEqual(result["whole_days"]["7d_include"], {"gained": 0, "lost": 0})
        self.assertNotIn("last_step", result)
        self.assertEqual(result["from_watch"]["full_scan_rows"], 4)

    def test_ambiguous_and_passed_deadlines_are_excluded(self):
        start, end = phase(10, 17), phase(16, 30)
        end.blocked.add(("1", "0", "A"))
        self.assertEqual(m.two(start, end)["linked"], 1)
        self.assertEqual(m.two(phase(10, 16), end)["all_watches"], 0)
        with self.assertRaises(ValueError):
            m.two(end, end)

    def test_missing_and_different_terms_never_count_as_changed_dates(self):
        a, z = phase(10, 24), phase(16, 22)
        z.offers[("1", "0", "B")] = z.offers.pop(("1", "0", "A"))
        z.offers[("1", "1", "A")] = m.c.Offer(
            date(2026, 10, 1), date(2026, 10, 22), b"updated"
        )
        out = m.two(a, z)
        self.assertEqual(out["result"], {"missing": 1, "different_terms": 1})
        self.assertEqual(out["linked"], 0)
        self.assertEqual(out["from_watch"]["checks"], 2)

    def test_report_groups_stay_separate(self):
        report = json.loads(m.OUT.read_bytes())
        m.validate(report)
        self.assertEqual(sum(x["linked"] for x in report["two"].values()), 10602)
        self.assertEqual(report["three"][m.LARGE]["linked"], 6480)
        self.assertEqual(report["three"][m.LARGE]["changed_campaigns"], 0)
        report["two"]["kingstore"]["whole_days"]["7d_exclude"]["missed_lost"] = 0
        with self.assertRaises(ValueError):
            m.validate(report)
