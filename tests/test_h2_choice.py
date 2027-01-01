"""Offline checks for the fixed-before-observation public page selector."""

import json
import unittest
from copy import deepcopy
from itertools import pairwise

from optional import h2_choice as lab


class H2Choice(unittest.TestCase):
    def test_tail_pages_and_invalid_inputs(self):
        self.assertEqual(lab.pages([216], 8), (1,))
        self.assertEqual(lab.pages([0, 1, 192, 216], 32), (32, 25))
        self.assertEqual(lab.pages([216, 1], 217), (217,))
        self.assertEqual(lab.candidates([216]), [1, 8])
        self.assertEqual(lab.choose([216]), 1)
        for invalid in ([], [-1], [217], [2, 2], [True], ["1"]):
            with self.assertRaises(ValueError):
                lab.choose(invalid)

    def test_model_includes_first_fetch_and_all_revalidations(self):
        self.assertEqual(lab.score([0, 7], 8, 0), 24 * 96 + 192)
        self.assertEqual(lab.score([0, 7], 8, 1), 24 * (96 + 192))
        self.assertAlmostEqual(
            lab.score([0, 7], 8, 0.5), 24 * 96 + 192 * (1 + 23 * 255 / 256)
        )
        self.assertEqual(lab.choose(range(8)), 8)
        self.assertEqual(lab.choose(range(32)), 32)
        self.assertEqual(lab.choose(range(217)), 217)

    def test_filter_and_competitor_include_all_widths(self):
        for watch in (lab.h2_prices.portfolios() | lab.held_out()).values():
            table = [{w: lab.score(watch, w, p) for w in lab.WIDTHS} for p in lab.GRID]
            possible = [w for w in lab.WIDTHS if all(row[w] <= row[1] for row in table)]
            best = min(
                possible, key=lambda w: max(row[w] / min(row.values()) for row in table)
            )
            self.assertEqual(lab.candidates(watch), possible)
            self.assertEqual(lab.choose(reversed(watch)), best)
        watch = lab.held_out()["random16a"]
        self.assertEqual(lab.cold(watch), 217)
        self.assertEqual(lab.choose(watch), 1)

    def test_disjoint_portfolios_and_shift(self):
        fresh = {tuple(group) for group in lab.held_out().values()}
        prior = {tuple(group) for group in lab.h2_prices.portfolios().values()}
        self.assertEqual(len(fresh), 25)
        self.assertFalse(fresh & prior)

        def counts(name):
            frames = list(lab.history(name))
            return [
                sum(a != b for a, b in zip(prev["items"], nxt["items"], strict=True))
                for prev, nxt in pairwise(frames)
            ]

        rise, fall = counts("rise"), counts("fall")
        self.assertLess(sum(rise[:11]), sum(fall[:11]))
        self.assertGreater(sum(rise[11:]), sum(fall[11:]))

    def test_archive_and_drift(self):
        report = json.loads(lab.REPORT.read_bytes())
        lab.verify(report)
        self.assertEqual(len(report["profiles"]), 400)
        checks = {
            row["prices_checked"] for row in report["summary"]["holdout"].values()
        }
        self.assertEqual(checks, {sum(map(len, lab.held_out().values())) * 24 * 4})
        self.assertEqual(report["summary"]["holdout"]["guarded"]["cases"], 100)
        damaged = deepcopy(report)
        damaged["profiles"]["random8a.crise.w8"]["status304"] += 1
        with self.assertRaises(ValueError):
            lab.verify(damaged)
        report["summary"]["holdout"]["guarded"]["bytes"] += 1
        with self.assertRaises(ValueError):
            lab.verify(report)

    def test_hindsight_never_exceeds_individual_or_any_other_method(self):
        summary = json.loads(lab.REPORT.read_bytes())["summary"]
        for group in summary.values():
            best = group["hindsight"]
            self.assertEqual(best["above_individual"], 0)
            self.assertEqual(best["minimum_bytes_cases"], best["cases"])
            self.assertEqual(best["max_to_hindsight"], 1)
            for row in group.values():
                self.assertLessEqual(best["bytes"], row["bytes"])

    def test_documented_selection_table_matches_archive(self):
        rows = json.loads(lab.REPORT.read_bytes())["summary"]["holdout"]
        text = (lab.REPORT.parents[1] / "research/h2-choice.ko.md").read_text()
        table = text.replace("**", "").splitlines()
        labels = {
            "fixed1": "항상 개별",
            "fixed8": "항상 8개",
            "fixed32": "항상 32개",
            "fixed217": "항상 217개",
            "cold": "첫 회 예상량만 최소화",
            "guarded": "여러 변경률을 고려한 사전 선택",
            "hindsight": "실측 뒤 조건별 최소 선택",
        }
        for method, label in labels.items():
            row = rows[method]
            expected = (
                f"| {label} | {row['bytes']:,} | {row['requests']:,} | "
                f"{row['minimum_bytes_cases']} | {row['above_individual']} | "
                f"{row['max_to_hindsight']:.2f} |"
            )
            self.assertIn(expected, table)
