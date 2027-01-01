"""Independent coverage, batching, clock-edge, and field loss checks."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import product

from optional import settle_history as h
from optional import settle_history_fuel as fuel
from optional import settle_history_wait as w


class Settle(unittest.TestCase):
    def test_ambiguous_clock_breaks_chain(self):
        stats = Counter()
        points = [
            (1, 58, 100),
            (1, 59, 120),
            (1, 60, 110),
            (1, 60, 120),
            (1, 61, 100),
            (1, 62, 100),
            (1, 63, 101),
            (2, 58, 200),
            (2, 59, 150),
        ]
        rows = sorted(fuel.changes(points, stats))
        self.assertEqual(rows, [(1, 59), (1, 63), (2, 59)])
        self.assertEqual(
            (stats["same"], stats["conflict"], stats["repeated_label"]), (1, 1, 1)
        )
        self.assertEqual(fuel.bins(rows, 1), {2: 1, 1: 1})
        self.assertEqual(fuel.bins(rows, 86400), {2: 1})

    def test_seller_changes_and_rank(self):
        # C qualifies, B follows. Any change to A would affect the ranking if cheap enough.
        first = {1: {i: 100 for i in range(1, 8)}}
        now = {1: first[1] | {3: 90}}
        later = {1: now[1] | {2: 89, 4: 80, 5: 70, 6: 55, 7: 30}}
        tags = {i: ("A",) for i in range(1, 8)}
        d = h.analyze(iter([first, now, later]), tags)
        c = d["cases"]
        self.assertEqual((c["n"], c["good"], c["bad"], c["gap"]), (6, 3, 3, 0))
        self.assertEqual((c["single_all"], c["single_sku"]), (30, 3))
        self.assertEqual(h.row(c, "sku")["valid"], 0)
        self.assertEqual(h.row(c, "all_three")["valid"], 3)
        self.assertEqual(h.row(c, "fallback4")["held"], 6)
        self.assertEqual(h.row(c, "shop")["unrelated"], 3)
        missing = h.analyze(iter([first, now, {}]), tags)["cases"]
        self.assertEqual((missing["gap"], missing["n"]), (6, 6))
        self.assertEqual(
            (h.row(missing, "gap")["held"], h.row(missing, "shop")["held"]), (6, 0)
        )

    def test_public_packet_cut_does_not_prove_safe(self):
        row = h.packets([5, 4, 2, 8, 3], {6})
        self.assertEqual(json.loads(row["truncate4"])["ids"], [2, 3, 4, 5])
        self.assertEqual(
            json.loads(row["sku"]),
            {"until": 1800000001500, "scope": "i", "ids": [2, 3, 4, 5, 8]},
        )
        self.assertEqual(row["fallback4"], row["shop"])
        self.assertEqual(row["fallback16"], row["sku"])
        self.assertEqual(len(set(h.packets([], []).values())), 1)
        c = Counter()
        h.cases(
            c,
            (8, 9, 10),
            {8, 9, 10},
            {8: 90, 9: 90, 10: 90},
            {8: 100, 9: 80, 10: 80},
            {2: 1, 3: 2, 4: 3, 5: 4, 8: 5},
            1,
        )
        self.assertEqual(h.row(c, "truncate4")["unsafe"], 2)
        self.assertEqual(h.row(c, "fallback4")["unsafe"], 0)

    def test_clock_by_formula(self):
        for length, slack in product(
            (1, 249, 250, 251, 999, 1500, 1501, 4000), (0, 250, 1500, 3000)
        ):
            t = w.clock(length, slack)
            n = min(length, slack, 1500)
            self.assertEqual(t["lost"], (length - n) / length)
            self.assertEqual(t["ms"], n * (n + 1) / (2 * length))
            self.assertEqual(t["early"], 0)
        self.assertEqual(w.clock(1000, 1500, error=-1)["early"], 1)
        self.assertEqual(w.clock(1000, 1500, error=750)["lost"], 0.25)
        self.assertEqual(w.clock(4000, 1500, "poll")["extra"], 5.0625)
        self.assertEqual(w.clock(250, 249, "poll")["lost"], 1)
        self.assertEqual(w.clock(250, 250, "poll")["lost"], 0)

    def test_dependent_loss(self):
        for n in range(1, 4):
            counts = {f"marks_{n}_bad": 1}
            trials = list(product((0, 1), repeat=n))
            vanished = sum(not any(t) for t in trials)
            self.assertEqual(w.hidden(counts, 0.5)["bad"], vanished / len(trials))
            latest_missing = sum(not t[-1] for t in trials)
            self.assertEqual(latest_missing * 2, len(trials))
        with self.assertRaises(ValueError):
            w.hidden({}, 1.1)

    def test_published_controls(self):
        for module in (h, fuel):
            path = h.RESULT if module == h else module.REPORT
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(), module.EXPECTED
            )
            module.verify(json.loads(path.read_bytes()))
        data = json.loads(h.RESULT.read_bytes())
        expected = json.loads(w.REPORT.read_bytes())
        for key, months in (("first", h.OLD), ("additional", [h.NEW])):
            self.assertEqual(w.report(data, months), expected[key])
            c = h.pools(data, months)
            self.assertGreater(c["shop_good"], 10 * c["sku_good"])
            self.assertLess(c["shop_good"], 10 * c["all_three_good"])
            self.assertEqual(w.hidden(c, 1)["bad"], c["bad"])
            self.assertEqual(w.hidden(c, 1, "tri")["bad"], c["bad"])
            critical = w.threshold(c)["no_status"]
            self.assertAlmostEqual(w.if_missing(c, critical)["ratio"], 10)
            self.assertLess(w.if_missing(c, critical + 0.001)["ratio"], 10)
        data[h.NEW]["cases"]["marks_0_good"] += 1
        with self.assertRaises(ValueError):
            h.verify(data)

    def test_public_response_and_local_check_are_different_costs(self):
        data = json.loads(h.RESULT.read_bytes())
        c = h.pools(data, h.OLD)
        size = h.pools(data, h.OLD, "size")
        self.assertEqual(c["n"], 914886)
        self.assertLess(size["fallback16"], size["truncate16"])
        self.assertEqual(h.row(c, "truncate16")["unsafe"], 11999)
        self.assertEqual(h.row(c, "fallback16")["unsafe"], 0)
        # A common item body is sent once per device, regardless of its rank filter.
        self.assertAlmostEqual(size["sku"] / c["n"], 72.99, places=2)
        self.assertAlmostEqual(c["any_edits"] * 10 / c["n"], 6.34, places=2)
        self.assertEqual(c["tri_1_bad"] + c["tri_2_bad"] + c["tri_3_bad"], c["bad"])
        self.assertAlmostEqual(w.hidden(c, 0.1, "tri")["bad"], 14180.568)
        self.assertEqual(w.simulate(c, "all_three", 4000, 1500)["lost_valid"], 75515)
