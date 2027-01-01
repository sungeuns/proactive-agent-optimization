"""Synthetic graphs and aggregate-only checks of merchant workload comparisons."""

import json
import random
import unittest
from collections import Counter
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from optional import catch_bridge_cost as c

WINDOW = ("2026-04-01", "2026-04-30")
EXTEND = ("2026-04-01", "2026-05-01")


def make_graph(products, groups, dates=WINDOW):
    return {str(i): [(str(i % groups), dates, i + 1)] for i in range(products)}


class TestBridgeCost(unittest.TestCase):
    def test_tenfold_scope(self):
        for n, k in [
            (1, 1),
            (20, 1),
            (20, 2),
            (100, 1),
            (100, 10),
            (100, 11),
            (100, 100),
            (101, 101),
            (201, 3),
        ]:
            graph = make_graph(n, k)
            _, stats = c.score(graph, list(graph), None)
            self.assertEqual(stats["single"], n + k)
            pages = len(range(0, n, 100))
            self.assertEqual(stats["batch"], pages + k)
            self.assertEqual(stats["reuse"], stats["batch"])
            self.assertEqual(stats["both"], pages + len(range(0, k, 100)))
            self.assertEqual(stats["cartBatch"], n + pages + k)
            self.assertEqual(stats["ten"], int((n + k) / (pages + k) >= 10))
            self.assertEqual(stats["groupGzip"], stats["groupPatchGzip"])

    def test_ambiguous_is_not_an_eligibility_decision(self):
        graph = make_graph(100, 1)
        graph["0"].extend([(str(i), WINDOW, 500) for i in range(1, 105)])
        board, cost = c.score(graph, list(graph), None)
        self.assertEqual(
            (cost["overlap"], cost["offers"], cost["pairs"]), (1, 105, 204)
        )
        self.assertEqual(cost["both"], 3)
        self.assertEqual(board["104"][1], {"0": 500})
        self.assertEqual(board["0"][1]["0"], 1)

    def test_stable_id_changed_deadlines_and_equal_list(self):
        graph = make_graph(20, 1)
        prior, _ = c.score(graph, list(graph), None)
        _, stable = c.score(graph, list(graph), prior)
        self.assertEqual((stable["reuse"], stable["batch"], stable["renew"]), (2, 2, 0))
        self.assertEqual(stable["rowPatch"], 2)
        self.assertEqual(stable["groupPatch"], 2)
        graph = make_graph(20, 1, EXTEND)
        board, diff = c.score(graph, list(graph), prior)
        self.assertEqual((diff["dateChanges"], diff["affected"]), (1, 20))
        self.assertEqual(diff["more"], 1)
        self.assertEqual(diff["reuse"], 3)
        self.assertEqual(c.encode(prior, board, True), [["0", *EXTEND, []]])
        self.assertEqual(len(c.encode(prior, board, False)), 20)

    def test_caches_are_scoped(self):
        graph = make_graph(100, 5)
        a = ("retail", "A")
        b = ("retail", "B")
        files = [
            {},
            {a: graph},
            {a: graph, b: graph},
            {a: make_graph(3, 1)},
            {a: graph, b: graph},
        ]
        with patch.object(
            c,
            "observe",
            side_effect=[(Counter(days=1), f, {k: 120 for k in f}) for f in files],
        ):
            data = c.panel([()] * len(files))
        self.assertEqual(data["sizes"]["100"]["cold"], 4)
        self.assertEqual(data["sizes"]["100"]["warm"], 1)
        self.assertEqual(data["sizes"]["all"]["warm"], 3)
        self.assertEqual(data["sizes"]["1"]["lists"], 6)

    def test_unrelated_promotions_change_the_threshold(self):
        graph = make_graph(100, 80)
        board, start = c.score(graph, list(graph), None, 699)
        self.assertEqual(
            (start["both"], start["listed"], start["listedTen"]), (2, 8, 1)
        )
        self.assertEqual((start["listedCache"], start["fallbackTen"]), (81, 0))
        _, larger = c.score(graph, list(graph), board, 701)
        self.assertEqual(
            (larger["listed"], larger["listedTen"], larger["listedCache"]), (9, 0, 9)
        )
        _, small = c.score(graph, list(graph), board, 300)
        self.assertEqual(
            (small["listedFivePct"], small["fallbackTen"], small["spare"]), (8, 1, 4)
        )
        with self.assertRaises(ValueError):
            c.score(graph, list(graph), {}, 10)

    def test_reject_inconsistent_date(self):
        graph = make_graph(3, 1)
        graph["0"] = [("0", EXTEND, 100)]
        with self.assertRaises(ValueError):
            c.basket(graph, list(graph))

    def test_randomized_patches_and_removals(self):
        rng = random.Random(4017)
        prior = {}
        for _ in range(160):
            new = {}
            for k in "abcd":
                items = {
                    sku: rng.randint(1, 5) for sku in "01234" if rng.random() < 0.5
                }
                if items and rng.random() > 0.25:
                    new[k] = (rng.choice([WINDOW, EXTEND]), items)
            for shared in (False, True):
                payload = c.encode(prior, new, shared)
                restored = c.restore(prior, json.loads(json.dumps(payload)), shared)
                self.assertEqual(restored, new)
                self.assertEqual(bool(payload), prior != new)
                if not shared:
                    # Nondictionary client retaining dates on each individual pair.
                    def expand(rows):
                        return {
                            (k, s): [price, *period]
                            for k, (period, items) in rows.items()
                            for s, price in items.items()
                        }

                    flat = expand(prior)
                    for k, sku, *row in payload:
                        if row:
                            flat[k, sku] = row
                        else:
                            del flat[k, sku]
                    self.assertEqual(flat, expand(new))
            prior = new

    def test_exclude_inactive_and_preserve_empty_branch(self):
        start = date(2026, 4, 1)
        end = date(2026, 5, 1)
        keys = [("shop", str(i), str(i)) for i in range(4)]

        def scan(_, capture):
            offer = SimpleNamespace(start=start, end=end)
            offers = dict.fromkeys(keys, offer)
            offers[keys[1]] = SimpleNamespace(start=date(2026, 3, 1), end=start)
            offers[keys[2]] = SimpleNamespace(start=end, end=date(2026, 6, 1))
            capture.update({k: {"A": Decimal("11.02")} for k in keys})
            capture[keys[-1]] = {}
            return start, offers, {"blocked": 1, "sha256": "ok"}

        with patch.object(c.retail.nativehistory.h, "read", side_effect=scan):
            counts, stores, directory = c.observe(
                c.PLAN, "2026-04-01", "ok", c.PLAN.stat().st_size
            )
        self.assertEqual(
            (counts["included"], counts["outside"], counts["noUnit"], counts["empty"]),
            (1, 2, 1, 3),
        )
        self.assertEqual(stores[("shop", "0")]["A"], [("0", EXTEND, 110200)])
        self.assertEqual(directory, {key[:2]: 1 for key in keys})

    def test_report_checks(self):
        obj = c.validate(json.loads(c.OUT.read_bytes()))
        self.assertEqual(obj["totals"]["base"]["scope"]["days"], 76)
        self.assertEqual(obj["totals"]["repeat"]["scope"]["days"], 26)
        obj["series"]["netiv_new"]["sizes"]["100"]["single"] += 1
        with self.assertRaises(ValueError):
            c.validate(obj)
