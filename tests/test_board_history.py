"""Independent checks on coverage, monthly source totals and request arithmetic."""

import json
import unittest
from math import ceil

from optional import board_history as b


class BoardHistory(unittest.TestCase):
    def test_rank_cut_and_delivery(self):
        self.assertEqual(
            b.rank({i: 7 for i in reversed(range(103))}), tuple(range(100))
        )
        self.assertEqual(b.delivered(1999, 250), 2249)
        self.assertEqual(b.delivered(2000, 250), 2000)
        # A price reduction can lose free shipping and exceed the user's cap.
        prices = [{}, {1: 0}, {1: 1900}, {1: 1650}, {1: 1600}]
        tasks = b.schedules([(0, [(1, 2000)])], prices, 250)
        self.assertEqual(tasks, [(0, [(1, 1900, 4)])])
        s = b.summarize([b.measure(tasks, prices, range(100), 10)])
        self.assertEqual(
            (s["costs"]["watches"], s["costs"]["price_under"], s["costs"]["unknown"]),
            (4, 2, 2),
        )
        self.assertEqual((s["mixed"]["offline_hits"], s["all"]["custom_get"]), (1, 2))

    def test_download_before_missing_price(self):
        # One complete, one partial, one conflicting, one outside the sample.
        tasks = [
            (9, [(0, 50, 1)]),
            (0, [(1, 50, 1), (100, 40, None)]),
            (0, [(2, 50, None)]),
            (10, [(0, 50, 1)]),
        ]
        s = b.summarize(
            [b.measure(tasks, [{0: 50, 1: 50, 2: 0, 100: 60}], range(100), 10)]
        )
        self.assertEqual(s["costs"]["personal_get"], 3)
        self.assertEqual(s["costs"]["operator_get"], 1)
        self.assertEqual(s["costs"]["operator_fixed_origin"], 2)
        for k, pages, used in (("all", 2, 1), ("mixed", 3, 2)):
            route = s[k]
            self.assertEqual(route["fixed_downloads"], pages)
            self.assertEqual(route["custom_get"], 2)
            self.assertEqual(route["client_get"], pages + 2)
            self.assertEqual(route["offline_hits"], used)
            self.assertEqual(route["unused_download_rows"], pages * 100 - used)
            self.assertEqual(route["delivered_rows"], 4 + pages * 100 - used)
            self.assertEqual(route["origin_registration_and_check"], 1 + 2 + 4 + 2)

    def test_large_portfolio_deduplicates_pages(self):
        tasks = [(0, [(i, 10, None) for i in range(101)]), (1, [(99, 10, None)])]
        prices = [dict.fromkeys(range(101), 20)] * 14
        for n, pages, custom in ((100, 28, 14), (200, 42, 0)):
            panel = b.measure(tasks, prices, range(n), 10)
            b.verify_panel(panel, n // 100)
            s = b.summarize([panel])
            self.assertEqual(s["costs"]["operator_unique_rows"], 1414)
            self.assertEqual(s["costs"]["personal_get"], 42)
            self.assertEqual(s["mixed"]["fixed_downloads"], pages)
            self.assertEqual(s["mixed"]["custom_get"], custom)
            self.assertEqual(s["all"]["custom_get"], 2 * custom)
        for bad in (range(99), [0] * 100):
            with self.assertRaises(ValueError):
                b.measure(tasks, prices, bad, 10)

    def test_source_alignment(self):
        data = json.loads(b.REPORT.read_bytes())
        b.verify(data)
        old = json.loads(b.source.PAGES.read_bytes())["november"]["cases"][
            "return-10-14"
        ]
        free = b.summarize([data["months"]["2019-Nov"]["panels"]["free"]])
        self.assertEqual(old["enrolled"], free["enrollment"]["enrolled"])
        for a, c in (
            ("watches", "watches"),
            ("agent", "personal_get"),
            ("batch", "operator_get"),
            ("hit", "follow_up"),
        ):
            self.assertEqual(old[a], free["costs"][c])
        previous = json.loads(b.REPORT.with_name("turns-interest.json").read_bytes())
        for month, v in previous.items():
            self.assertEqual(v["source"]["included"], data["sources"][month]["used"])
            self.assertEqual(
                v["source"]["enrolled"],
                data["months"][month]["panels"]["main"]["initial"]["enrolled"],
            )

    def test_summary_arithmetic(self):
        d = json.loads(b.REPORT.read_bytes())
        replace = []
        for k, pages in (("main", 1), ("thousand", 10), ("five_thousand", 50)):
            days = [
                dict(zip(d["columns"], row, strict=True))
                for v in d["months"].values()
                for row in v["panels"][k]["days"]
            ]
            s = d["summary"][k]
            self.assertEqual(
                s["costs"]["operator_get"],
                sum(ceil(day["distinct"] / 100) for day in days),
            )
            self.assertEqual(
                s["costs"]["operator_fixed_origin"],
                sum(
                    pages + ceil((day["distinct"] - day["unique_covered"]) / 100)
                    for day in days
                ),
            )
            for route in ("all", "mixed"):
                r = s[route]
                self.assertEqual(
                    r["replaced_get"], sum(day["all_usable"] for day in days)
                )
                self.assertEqual(
                    r["delivered_rows"], r["unused_download_rows"] + 186780
                )
                self.assertEqual(
                    r["origin_with_generation"], 101449 - r["replaced_get"] + 56 * pages
                )
            replace.append(s["mixed"]["replaced_get"])
        self.assertEqual(replace, [15198, 39651, 62327])
        self.assertTrue(replace[0] < replace[1] < replace[2])

    def test_reject_mutation(self):
        for key in ("unknown", "watches", "mixed_pages", "available_slots"):
            d = json.loads(b.REPORT.read_bytes())
            d["months"]["2019-Nov"]["panels"]["main"]["days"][0][
                b.FIELDS.index(key)
            ] += 1
            d["summary"] = b.summary(d)
            with self.assertRaises(ValueError):
                b.verify(d)
        d = json.loads(b.REPORT.read_bytes())
        d["summary"]["main"]["mixed"]["fixed_downloads"] += 1
        with self.assertRaises(ValueError):
            b.verify(d)

    def test_larger_pages_share_prefix(self):
        d = json.loads(b.REPORT.read_bytes())
        d["months"]["2019-Dec"]["panels"]["thousand"]["days"][5][
            b.FIELDS.index("top_ten")
        ] -= 1
        d["summary"] = b.summary(d)
        with self.assertRaises(ValueError):
            b.verify(d)
