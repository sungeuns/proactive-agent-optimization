"""Daily quote replay checks with no personal data or source archives."""

import json
import unittest
from dataclasses import replace

from optional import floor_history as f


def watch(prices, **changes):
    base = f.q.Watch(
        1000,
        tuple(prices) + (0,) * (14 - len(prices)),
        0,
        (False, False),
        True,
        False,
        False,
    )
    return replace(base, **changes)


class FloorHistoryTests(unittest.TestCase):
    def test_timeout_is_not_a_rejected_quote(self):
        panel = f.prepare([watch([1000] * 3), watch([900] * 3)])
        for cache in ("same", "low"):
            row, hits = f.queue(panel, "max", "fixed", cache, 1)
            self.assertEqual(hits, set())
            self.assertEqual((row["calls"], row["any"], row["by_next"]), (2, 1, 1))
            row, hits = f.queue(panel, "max", "slack", cache, 1)
            self.assertEqual(hits, {1})
            self.assertEqual(row["first"], 1)

    def test_latest_only_on_return_and_no_second_alert(self):
        cases = [watch([0] * 6 + [900, 0, 0]), watch([0] * 6 + [900] * 6)]
        reference = f.prepare(cases)
        offline = f.prepare(cases, impairment="offline")
        self.assertEqual(offline.truth, reference.truth)
        row, _ = f.queue(offline, "scope", "fixed", "low", None)
        self.assertEqual(
            (row["calls"], row["first"], row["by_next"], row["any"]), (1, 0, 0, 1)
        )

    def test_simultaneous_price_and_membership_renewal(self):
        panel = f.prepare([watch([1000] * 14, member=(False, True))])
        for ruling in ("low", "same"):
            row, hits = f.queue(panel, "scope", "expected", ruling, 1)
            self.assertEqual((row["calls"], row["not_eligible"], hits), (2, 1, {0}))
        zero, _ = f.queue(panel, "scope", "expected", "low", 0)
        self.assertEqual(zero["calls"], 0)

    def test_old_price_not_used_as_private_response(self):
        candidates = [watch([900, 1200, 900])]
        panel = f.prepare(candidates, impairment="previous")
        row, _ = f.queue(panel, "scope", "slack", "low", None)
        self.assertEqual((row["calls"], row["any"]), (1, 0))
        self.assertEqual(panel.demand[0], 1)

    def test_no_private_information_used_for_order(self):
        cases = [watch([1000]), watch([800], fee=499), watch([945], rank=99)]
        known = f.prepare(cases)
        changed = f.prepare([replace(w, member=(True, True)) for w in cases])
        self.assertEqual(known.day, changed.day)
        self.assertNotEqual(known.truth, changed.truth)
        self.assertEqual(known.day[0]["max", "slack"], [1, 2, 0])
        self.assertEqual(set(known.day[0]["scope", "fixed"]), {0, 2})
        self.assertEqual(known.day[0]["scope", "expected"], [2, 0])

    def test_shared_order_gains_and_ceiling(self):
        panel = f.prepare([watch([900], fee=499), watch([901])])
        result = f.compare(panel, 1, "fixed", "same")
        self.assertEqual(result["ceiling"], 1)
        self.assertEqual(result["routes"]["item"]["gained_by_scope"], 1)
        self.assertEqual(result["routes"]["scope"]["first"], 1)
        with self.assertRaises(ValueError):
            f.queue(panel, "item", "fixed", "low", -1)

    def test_all_recorded_cases_and_same_unlimited_cost(self):
        report = json.loads(f.OUT.read_bytes())
        source = json.loads(f.q.OUT.read_bytes())
        for month, p in report.items():
            prior = source[month]
            self.assertEqual(p["source"], prior["source"])
            for width in (1, 10, 100):
                section = p[str(width)]
                count = section["eligible"]
                self.assertEqual(sum(section["first_by_day"]), count)
                self.assertEqual(
                    count, prior["sweep"]["percent_1_to_100"][width - 1][0]
                )
                for name, stats in section["runs"].items():
                    amount = name.split("-")[0]
                    for method, r in stats["routes"].items():
                        self.assertLessEqual(r["first"], stats["ceiling"])
                        self.assertLessEqual(r["first"], r["by_next"])
                        self.assertLessEqual(r["by_next"], r["any"])
                        self.assertLessEqual(r["any"], count)
                        self.assertEqual(r["calls"], r["not_eligible"] + r["any"])
                        if amount != "all":
                            self.assertLessEqual(r["calls"], 14 * int(amount))
                        else:
                            self.assertEqual(r["first"], count)
                            if width == 10 and method in f.METHODS:
                                cohort = prior["cases"]["listed"]["methods"]
                                cache = name.split("-")[2]
                                self.assertEqual(
                                    r["calls"], cohort[f"{method}_{cache}"]["calls"]
                                )
                        if method in ("max", "item"):
                            self.assertEqual(
                                r["first"] + r["gained_by_scope"] - r["lost_by_scope"],
                                stats["routes"]["scope"]["first"],
                            )

    def test_credit_cannot_transfer_from_the_future(self):
        monthly = f.prepare([watch([0, 900])] * 1001)
        flat = f.compare(monthly, 500, "expected", "low")
        saved = f.compare(monthly, 500, "expected", "low", carry=True)
        self.assertEqual(flat["ceiling"], 500)
        self.assertEqual(saved["ceiling"], 1000)
        self.assertEqual(saved["routes"]["keep_order"]["first"], 1000)
        self.assertEqual(f.allowance(500, 9, 100, True), 2500)
        self.assertEqual(f.allowance(500, 0, 0, True), 500)

    def test_filter_reuses_original_item_order(self):
        watches = [
            watch([935], fee=199),
            watch([950]),
            watch([945], fee=499),
            watch([900]),
        ]
        panel = f.prepare(watches)
        original = panel.day[0]["item", "expected"]
        narrowed = set(panel.day[0]["scope", "expected"])
        self.assertEqual(
            panel.day[0]["scope", "keep_order"], [i for i in original if i in narrowed]
        )

    def test_order_preservation_depends_on_current_data(self):
        report = json.loads(f.OUT.read_bytes())
        now = f.aggregate(report, f.key(500, "expected", "low"))["routes"]
        stale = f.aggregate(report, f.key(500, "expected", "low", "previous"))["routes"]
        self.assertEqual(now["keep_order"]["first"], 2370)
        self.assertEqual(now["keep_order"]["lost_vs_item"], 0)
        self.assertEqual(stale["keep_order"]["lost_vs_item"], 26)
        for group in report.values():
            for scenario in ("1", "10", "100"):
                for run in group[scenario]["runs"].values():
                    rows = run["routes"]
                    if "keep_order" in rows:
                        kept = rows["keep_order"]
                        self.assertEqual(
                            kept["first"],
                            rows["item"]["first"]
                            + kept["gained_vs_item"]
                            - kept["lost_vs_item"],
                        )
