"""Budget crossings on full boards, compared with the independent CSV example."""

import itertools
import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_renew_livecross_data as d
from tools import offerwatch_renew_livecross_replay as demo


def fixed(values, step, cap, *, flags=None):
    watched = d.Item("a", 0, d.transitions(list(enumerate(values))))
    other = d.Item("b", 0, [(i, 100 + i) for i in range(len(values))])
    board = d.build_board([watched, other], step)
    return d.watch(watched.prices, cap, step, board, board.tick, {}, {}, flags)


def csv_reference(values, step, cap):
    rows = ["revision,watched,other,wake"]
    for i, v in enumerate(values):
        wake = int(i % step == 0 or i == len(values) - 1)
        rows.append(f"{i + 1},{v or ''},{i + 100},{wake}")
    return demo.compare("\n".join(rows).encode(), cap)


class BudgetTests(unittest.TestCase):
    def test_all_four_release_paths(self):
        checked = 0
        for first in (90, 105):
            for tail in itertools.product((None, 90, 100, 105), repeat=4):
                for step in (1, 2, 3, 4):
                    values = (first, *tail)
                    result = fixed(values, step, 100)
                    reference = csv_reference(values, step, 100)
                    truth = reference["methods"]
                    self.assertEqual(result["visible"], truth["history"]["hits"])
                    self.assertEqual(result["adjacent"], truth["adjacent"]["hits"])
                    self.assertEqual(result["endpoints"], truth["endpoints"]["hits"])
                    self.assertEqual(
                        result["falseEndpoint"], truth["endpoints"]["false"]
                    )
                    paired = sum(r["entry"] == r["end"] for r in reference["windows"])
                    self.assertEqual(result["tail64"], paired)
                    self.assertEqual(
                        result["inBudget"],
                        sum(
                            bool(values[r["end"] - 1] and values[r["end"] - 1] <= 100)
                            for r in reference["windows"]
                        ),
                    )
                    checked += 1
        self.assertEqual(checked, 2048)

    def test_active_discount_reopened_at_same_amount(self):
        a = fixed([105, 105, 90, 110, 90], 2, 100)
        self.assertEqual((a["events"], a["visible"], a["repeat"]), (2, 2, 1))
        self.assertEqual((a["same"], a["endpoints"], a["price"]), (1, 1, 1))
        b = fixed([105, 90, 95, 105, 102], 2, 100)
        self.assertEqual((b["visible"], b["tail64"], b["own"]), (1, 0, 0))
        c = fixed([90, 110, 90, 90, 90], 4, 100)
        self.assertEqual((c["visible"], c["either"], c["own"]), (1, 0, 1))

    def test_entire_episodes_can_close_between_reads(self):
        a = fixed([110, 100, 105, 90, 90], 4, 100)
        self.assertEqual(
            (a["events"], a["visible"], a["own"], a["tail64"]), (2, 1, 1, 0)
        )
        b = fixed([110, 90, 120, 90, 120], 4, 100)
        self.assertEqual((b["events"], b["visible"]), (2, 0))

    def test_unknown_breaks_prior_high_evidence(self):
        a = fixed([110, 99, None, 90, 80], 4, 100)
        self.assertEqual(
            (a["events"], a["visible"], a["falseEndpoint"], a["possibleExtra"]),
            (1, 0, 1, 1),
        )
        b = fixed([110, None, 110, 90, 80], 4, 100)
        self.assertEqual((b["visible"], b["falseEndpoint"], b["own"]), (1, 0, 0))
        self.assertEqual(d.summary(110, [99, None, 90, 80]), 90)
        self.assertEqual(d.summary(110, [None, 110, 90, 80]), 110)

    def test_peer_edits_are_not_new_interested_price_drops(self):
        a = fixed([105, 90, 90, 90, None, 90, 90], 1, 100)
        self.assertEqual((a["visible"], a["duplicates"], a["unproven"]), (1, 2, 2))
        b = fixed([90, 90, 90], 1, 100)
        self.assertEqual((b["duplicates"], b["events"]), (2, 0))

    def test_registration_uses_latest_and_prior_only(self):
        before = [(1, 90), (10, 100)]
        a = d.prepare("a", "k", before + [(12, 95), (13, None)], 10, 13)
        b = d.prepare("a", "k", before + [(11, 110), (12, None)], 10, 13)
        self.assertEqual((a.order, a.activity), (b.order, b.activity))
        self.assertEqual(a.prices, [(0, 100), (2, 95)])
        self.assertIsNone(d.prepare("a", "k", [(1, 90), (2, None), (4, 90)], 3, 5))
        with self.assertRaises(ValueError):
            d.transitions([(0, 100), (1, 90), (1, 90)])


class WindowTests(unittest.TestCase):
    def test_time_and_row_limits(self):
        self.assertNotIn("retained", d.bounds(1, 5000, 8000, 1, 1))
        self.assertIn("retained", d.bounds(1, 5001, 8000, 1, 1))
        self.assertNotIn("retained1", d.bounds(1, 5001, 8000, 1, 1))
        self.assertEqual(
            d.bounds(1, 86400001, 86400001, 1, 1), ("retained", "refreshed")
        )
        self.assertNotIn("refreshed", d.bounds(1, 7999, 8000, 128, 1))
        self.assertIn("retained1", d.bounds(1, 7999, 8000, 128, 1))
        self.assertEqual(d.bounds(1, 7999, 8000, 129, 1), ())

    def test_real_archive_roundtrip_and_extra_tip(self):
        item = d.Item("a", 1, [(0, 110), (1, 90)])
        board = d.build_board([item], 2)
        clock = d.Timeline(2, 1000)
        examples = {}
        stats = Counter()
        flags = d.eligibility(board, clock, 2, [item], examples, stats)
        self.assertEqual(d.demonstrate(examples["refreshed"], clock)["rows"], 3)
        self.assertEqual(d.demonstrate(examples["retained"], clock)["rows"], 2)
        r = d.watch(item.prices, 100, 2, board, board.tick, {}, {}, flags)
        self.assertEqual((r["retainedAdjacent"], r["retainedTail"]), (1, 1))
        self.assertEqual(
            (r["refreshedHit"], r["refreshedAdjacent"], r["refreshedTail"]), (1, 0, 0)
        )

    def test_peer_sampling_uses_distinct_products(self):
        items = [d.Item(str(i), 100 - i, [(0, 101), (i + 1, 90)]) for i in range(65)]
        prior = d.peers(items, 100, True)
        self.assertEqual(d.select(prior, "0")[0], 64)
        self.assertEqual(d.select(prior, "64")[0], 63)


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = d.read()

    def test_retail_and_compute_counterexamples(self):
        for name, step, expected in (
            ("steam", 4, 1),
            ("wool", 4, 112),
            ("2025-11", 3600, 0),
        ):
            cell = self.doc["markets"][name]["groups"][name]["intervals"][str(step)][
                "99"
            ]
            self.assertEqual(cell["visible"] - cell["endpoints"], expected)
            self.assertLess(cell["tail64"], cell["endpoints"])

    def test_cannot_use_day_old_anchor_after_service(self):
        g = self.doc["markets"]["fuel"]["groups"]["Unleaded"]["intervals"]
        self.assertEqual(g["86400"]["99"]["refreshed1Hit"], 0)
        self.assertEqual(g["43200"]["99"]["refreshed1Hit"], 7080)

    def test_report_tables_reproduce_primary_counts(self):
        report = d.PLAN.with_name("catch-renew-livecross-data.ko.md").read_text()

        def present(label, fields):
            row = "| " + label + " | " + " | ".join(f"{v:,}" for v in fields) + " |"
            self.assertIn(row, report)

        cases = (
            ("steam", "미국 디지털 4판", 4),
            ("wool", "호주 식료품 4판", 4),
            ("Unleaded", "퀸즐랜드 무연 12시간", 43200),
            ("Diesel", "퀸즐랜드 경유 12시간", 43200),
            ("2024-09", "AWS 2024년 9월 6시간", 21600),
            ("2025-11", "AWS 2025년 11월 6시간", 21600),
        )
        for name, label, step in cases:
            source = "fuel" if name in d.FUELS else name
            group = self.doc["markets"][source]["groups"][name]
            cell = group["intervals"][str(step)]
            r = cell["99"]
            present(
                label,
                [
                    r[k]
                    for k in (
                        "items",
                        "events",
                        "visible",
                        "endpoints",
                        "falseEndpoint",
                        "tail64",
                        "own",
                    )
                ],
            )
            if name != "2024-09":
                present(
                    label,
                    [
                        r[k]
                        for k in (
                            "itemsVisible",
                            "repeat",
                            "samePriceRepeat",
                            "duplicates",
                            "unproven",
                        )
                    ],
                )
            if name not in ("2024-09", "Diesel"):
                present(
                    label,
                    [
                        r[k]
                        for k in (
                            "visible",
                            "retainedHit",
                            "retained1Hit",
                            "refreshedHit",
                            "refreshed1Hit",
                        )
                    ]
                    + [cell["audit"]["extraFrames"]],
                )
        examples = [
            ex
            for m in self.doc["markets"].values()
            for group in m["groups"].values()
            for interval in group["intervals"].values()
            for ex in interval["examples"].values()
        ]
        self.assertEqual(
            (len(examples), max(ex["bytes"] for ex in examples)), (25, 1438)
        )

    def test_summary_counter_tamper(self):
        g = deepcopy(self.doc["markets"]["fuel"]["groups"]["Diesel"])
        g["intervals"]["3600"]["99"]["events"] += 1
        with self.assertRaises(ValueError):
            d.verify_group("Diesel", g)


if __name__ == "__main__":
    unittest.main()
