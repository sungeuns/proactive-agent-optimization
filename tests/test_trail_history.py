"""Boundary and replay checks for the shared file experiment."""

import json
import unittest

from optional import trail_history as t


def prices(width, value=91):
    return (value,) * width + (100,) * (100 - width)


class TrailHistory(unittest.TestCase):
    def test_exact_wire_shape_and_expiry(self):
        a, b, c = list(t.build([prices(0), prices(1), prices(1)], 1700000000, 60, True))
        self.assertEqual(a["payloads"]["four"][1:], ([], []))
        self.assertEqual(b["payloads"]["four"], c["payloads"]["four"])
        raw = {
            "format": "ow-trail-1",
            "origin": "https://offerwatch.invalid",
            "at": 1700000060,
            "read": 1700000060,
            "tag": f"{2:032x}",
            "from": f"{1:032x}",
            "rows": [[10, "BOARD-001", 91, 250, 1700000300]],
        }
        self.assertEqual(
            b["payloads"]["four"],
            (len(json.dumps(raw, separators=(",", ":"))) + 1, [a["tag"]], [0]),
        )
        raw["rows"][0][-1] += 1
        with self.assertRaises(ValueError):
            t.decoded(raw, b["rows"])

    def test_four_five_delete_and_aba(self):
        f = list(
            t.build(
                [prices(0), prices(4), prices(0), prices(5), prices(1, 0)], 0, 60, False
            )
        )
        self.assertEqual(f[1]["payloads"]["four"][2], list(range(4)))
        self.assertNotEqual(f[0]["tag"], f[2]["tag"])
        self.assertEqual(f[3]["payloads"]["four"][1:], ([], []))
        self.assertEqual(f[3]["payloads"]["eight"][2], list(range(5)))
        for name in t.MODES:
            self.assertFalse(f[4]["payloads"][name][1])
        with self.assertRaises(ValueError):
            list(t.build([(1, 2)], 0, 60, False))

    def test_outage_guard_and_union(self):
        f = list(t.build([prices(n) for n in range(7)], 0, 60, False))
        r = t.calculate(f, [tuple(range(8))], True)
        self.assertEqual(r["base"]["offline"], 3)
        self.assertEqual(r["base"]["ignored_predecessor"], 3)
        self.assertEqual(r["costs"]["four"]["sheets"], 2)
        self.assertEqual(r["costs"]["chain"]["sheets"], 1)
        # All old values are removed, even when a SKU changes twice before resume.
        f = list(
            t.build(
                [prices(0), prices(1, 90), prices(1, 80), prices(1, 70)], 0, 60, False
            )
        )
        self.assertEqual(f[-1]["payloads"]["chain"][2], [0])
        self.assertEqual(f[-1]["rows"][0][2], 70)

    def test_missing_rows_and_rejection(self):
        f = list(t.build([prices(0)] + [prices(2)] * 7, 0, 60, False))
        r = t.calculate(f, [(0, 1)])
        self.assertEqual(r["base"]["missing_row"], 7)
        self.assertEqual(r["base"]["conditional_get_body"], 2)
        self.assertEqual(r["costs"]["four"]["extra_get"], 1)
        self.assertEqual(r["costs"]["four"]["get"], 8)
        self.assertEqual(r["costs"]["four"]["with_rejections_get"], 9)

    def test_true_availability_windows(self):
        a = 7 * t.DAY
        series = [
            (0, 1000),
            (a + 1, 990),
            (a + 25, 970),
            (a + 300, 991),
            (a + 400, 980),
        ]
        self.assertEqual(
            list(t.offers(series)), [(a + 1, a + 300), (a + 400, a + t.DAY)]
        )
        frames = list(t.build([prices(0), prices(1)], 0, 900, False))
        # Two seconds of fallback turn an exact 60-second lead into a miss.
        stats = t.deadlines(
            [[(0, 100), (a + 1, 90), (a + 966, 100)]], frames, 900, False
        )
        self.assertEqual(stats["direct_timely"], 1)
        self.assertEqual(stats.get("pulse_timely", 0), 0)
        self.assertEqual(stats["four_timely"], 1)

    def test_retail_profiles_match_board_interest(self):
        shop = json.loads(t.REPORT.read_bytes())
        t.verify(shop, json.loads(t.INTRADAY.read_bytes()))
        old = json.loads(t.p.board.REPORT.read_bytes())
        for month, r in shop.items():
            row = old["months"][month]["panels"]["recent"]["initial"]
            self.assertEqual(r["cohort"], row["people"])
            self.assertEqual(
                r["profiles"]["members"]["base"]["people"], row["all_members"]
            )
        base, costs = t.combine([d["profiles"]["members"] for d in shop.values()])
        self.assertEqual((base["people"], base["watches"]), (1415, 1521))
        self.assertGreater(
            costs["four"]["with_woo_retry_bytes"], base["direct_weak_bytes"]
        )
        self.assertLess(
            costs["four"]["with_woo_retry_bytes"],
            costs["pulse"]["with_woo_retry_bytes"],
        )

    def test_empirical_crossover(self):
        spot = json.loads(t.INTRADAY.read_bytes())
        for width in ("1", "5", "20"):
            b, c = t.combine(
                [g["900"]["profiles"][width] for g in spot["boards"].values()]
            )
            self.assertEqual(c["sixteen"]["get"], b["direct_get"])
            self.assertEqual(
                c["sixteen"]["bytes"] < b["conditional_bytes"], width == "20"
            )
            self.assertEqual(c["sixteen"]["bytes"] < b["compact_bytes"], width == "20")
        b, c = t.combine([g["900"]["outage"] for g in spot["boards"].values()])
        self.assertEqual((b["ignored_predecessor"], b["checked"]), (71775, 2592000))
        self.assertGreater(c["chain"]["bytes"], c["sixteen"]["bytes"])
        self.assertLess(c["chain"]["get"], c["sixteen"]["get"])

    def test_cost_tamper(self):
        shop = json.loads(t.REPORT.read_bytes())
        shop["2019-Nov"]["profiles"]["members"]["costs"]["four"]["get"] += 1
        with self.assertRaises(ValueError):
            t.verify(shop, json.loads(t.INTRADAY.read_bytes()))

    def test_mixed_population_boundary(self):
        market = json.loads(t.INTRADAY.read_bytes())
        pages = [board["900"]["profiles"] for board in market["boards"].values()]
        small = sum(page["5"]["base"]["conditional_bytes"] for page in pages)
        large = sum(page["20"]["base"]["conditional_bytes"] for page in pages)
        common = sum(page["5"]["costs"]["sixteen"]["bytes"] for page in pages)
        self.assertLess(17 * small + 83 * large, 100 * common)
        self.assertGreater(16 * small + 84 * large, 100 * common)
        for page in pages:
            self.assertLess(
                page["20"]["costs"]["sixteen"]["bytes"],
                page["20"]["base"]["conditional_bytes"],
            )
