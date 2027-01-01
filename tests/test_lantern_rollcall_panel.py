"""Panel replay semantics and checks on only anonymized public summaries."""

import unittest
from datetime import date
from itertools import product
from types import SimpleNamespace

from optional import lantern_rollcall_panel as p


class PanelTests(unittest.TestCase):
    def test_visibility_is_distinct_from_matching_and_calendar(self):
        k = ("chain", "branch", "promo")
        key = k, "sku"
        start, end = date(2026, 10, 11), date(2026, 10, 12)
        stores = {k[:2]}
        offers = {k: SimpleNamespace(start=start, end=end)}
        units = {k: {"sku": 200}}
        self.assertEqual(p.status(key, 200, start, set(), {}, {}), "B")
        self.assertEqual(p.status(key, 200, start, stores, {}, {}), "P")
        self.assertEqual(p.status(key, 201, start, stores, offers, units), "U")
        self.assertEqual(p.status(key, 200, start, stores, offers, units), "Y")
        self.assertEqual(p.status(key, 200, end, stores, offers, units), "I")

    def test_missing_evidence_does_not_count_as_a_read_or_success(self):
        self.assertEqual(p.attempt("BBPY", range(4), "always"), (2, None))
        self.assertEqual(p.attempt("BBPY", range(4), "branch"), (2, 3))
        self.assertEqual(p.attempt("BBPY", range(4), "promotion"), (1, 3))
        self.assertEqual(p.attempt("BBPP", range(4), "promotion"), (0, None))
        self.assertEqual(p.attempt("UIY", range(3), "promotion"), (2, None))
        self.assertEqual(p.attempt("DDY", range(3), "promotion"), (2, None))

    def test_selection_changes_first_and_can_reverse_success(self):
        patterns = [[0, "UUUUUYY", 3], [0, "YYYYYYY", 2], [0, "YYUUUUU", 1]]
        sparse = p.score(patterns, (5, 6))["always"]
        dense = p.score(patterns, range(7))["always"]
        self.assertEqual((sparse["first"], sparse["found"]), (3, 5))
        self.assertEqual((dense["first"], dense["found"]), (3, 3))

    def test_perfect_lists_can_only_skip_misses(self):
        # Structural consequence of ideal coverage, not evidence of alert delivery.
        for trace in map("".join, product("BPUIY", repeat=5)):
            rows = p.score([(0, trace, 1)], range(5))
            for rule in ("always", "branch", "promotion"):
                self.assertEqual(rows[rule]["lost"], 0)
                self.assertLessEqual(rows[rule]["reads"], 2)
                self.assertLessEqual(rows[rule]["first"], rows[rule]["found"])

    def test_delayed_list_can_hide_a_short_reappearance(self):
        rows = p.score([(0, "PYP", 1)], range(3))
        self.assertEqual(rows["promotion"]["first"], 1)
        self.assertEqual(rows["lagged_promotion"]["lost"], 1)
        self.assertEqual(rows["lagged_promotion"]["reads"], 2)
        self.assertEqual(p.attempt("PYY", [0, 2], "lagged_promotion"), (1, None))

    def test_complete_panel_and_all_subsets(self):
        raw = p.verify()
        extra = [r for r in raw["files"] if r[0] in p.EXTRA]
        self.assertEqual(sum(r[4] for r in extra), 84372)
        self.assertEqual(sum(r[3] for r in extra), 459856371)
        for name, data in raw["metrics"].items():
            n = raw["groups"][name]["watches"]
            self.assertTrue(all(sum(r.values()) == n for r in data["by_version"]))
            masks = data["masks"]
            self.assertEqual(len({tuple(m["observed"]) for m in masks}), 32)
            for m in masks:
                self.assertEqual(m["observed"][-2:], [695, 696])
                self.assertEqual(m["rules"]["branch"], m["rules"]["always"])
            for rule in p.RULES:
                pair = data["dense_vs_sparse"][rule]
                self.assertEqual(
                    masks[-1]["rules"][rule]["found"]
                    - masks[0]["rules"][rule]["found"],
                    pair["gained"] - pair["lost"],
                )
        continuing = raw["metrics"]["continuing"]
        self.assertEqual(continuing["counts"]["hidden_gap"], 26)
        self.assertEqual(continuing["masks"][-1]["rules"]["promotion"]["found"], 747)
        self.assertEqual(raw["metrics"]["announced"]["counts"]["new_first"], 3)

    def test_distinct_chain(self):
        rows = p.verify(p.OTHER, p.OTHER_PIN, p.compare)["metrics"]
        self.assertTrue(all(r["missing_branch"] == 0 for r in rows))
        self.assertEqual(
            [r["rules"]["promotion"]["gained"] for r in rows], [30, 0, 10, 5, 10, 9, 0]
        )
        delayed = rows[3]["rules"]["lagged_promotion"]
        self.assertEqual((delayed["gained"], delayed["lost"]), (4, 1))

    def test_inconsistent_patterns_and_input_rejected(self):
        raw = p.verify()
        raw["files"][0][2] = "1" * 64
        with self.assertRaises(ValueError):
            p.evaluate(raw)
        for pattern in [[1, "YYYYYYY", 1], [0, "YYYYYY?", 1], [0, "YYY", 1]]:
            with self.assertRaises(ValueError):
                p.analyze(
                    {"watches": 1, "branches": 1, "products": 1, "patterns": [pattern]},
                    False,
                )
        other = p.verify(p.OTHER, p.OTHER_PIN, p.compare)
        other["windows"][0][2][0][1] = 0
        with self.assertRaises(ValueError):
            p.compare(other)
