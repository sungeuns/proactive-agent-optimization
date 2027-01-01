"""Cross-check exact pair accounting independently of the source archives."""

import itertools
import unittest
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import patch

from optional import lantern_latch_pulse_time_field as f

DAY = date(2026, 12, 14)


def example(lines, branches=("shop",)):
    prices = {}
    endings = {}
    for branch, sku, amounts, dates in lines:
        prices[branch, sku] = set(amounts)
        endings[branch, sku] = {(DAY + timedelta(days=d), "") for d in dates}
    return f.source.View(set(branches), prices, prices, endings)


class TimingField(unittest.TestCase):
    def test_exact_pair_formula_versus_enumerated_duos(self):
        # Every combination of expired, changed price, unchanged, different end.
        for n in range(1, 6):
            for items in itertools.combinations_with_replacement(
                ((0, False), (1, False), (1, True), (2, False), (2, True)), n
            ):
                expected = Counter()
                for duo in itertools.combinations(items, 2):
                    live = [i for i in duo if i[0] > 0]
                    valid = sum(i[1] for i in live)
                    first = int(len(live) == 2)
                    expected.update(
                        groups=1,
                        slots=2,
                        mixed_dates=int(duo[0][0] != duo[1][0]),
                        part_expired=int(len(live) == 1),
                        all_expired=int(not live),
                        first_batches=first,
                        first_checks=2 * first,
                        first_valid=valid * first,
                        item_batches=int(bool(live)),
                        item_checks=len(live),
                        item_valid=valid,
                        split_batches=len({i[0] for i in live}),
                        split_checks=len(live),
                        split_valid=valid,
                    )
                got = f.policy([i[0] for i in items], 0, sum(i[1] for i in items), True)
                f.check_policy(got, True)
                self.assertEqual(got, {k: expected[k] for k in f.FIELDS})

    def test_handoff_never_uses_a_later_expiry_to_revive_a_price(self):
        before = example([("shop", k, [99], [j]) for j, k in enumerate("abcde", 1)])
        after = example(
            [
                ("shop", "a", [99], [5]),
                ("shop", "b", [99], [2]),
                ("shop", "c", [100], [3]),
                ("shop", "d", [99], [4]),
                ("shop", "e", [99], [4]),
            ]
        )
        r = f.analyze({DAY: before, DAY + timedelta(days=1): after})["returns"]["1"]
        self.assertEqual(r["support"]["expired_same"], 1)
        self.assertEqual(r["support"]["changed"], 1)
        branch = r["branch"]
        self.assertEqual(branch["first_valid"], 0)
        self.assertEqual(branch["item_valid"], 3)
        self.assertEqual(branch["item_batches"], 1)
        self.assertEqual(branch["split_batches"], 4)
        self.assertEqual(branch["split_valid"], 3)
        self.assertEqual(r["pairs"]["first_valid"], 9)
        self.assertEqual(r["pairs"]["item_valid"], 12)

    def test_coverage_does_not_fill_gaps_or_match_across_stores(self):
        before = example(
            [("shop", k, [99], [9]) for k in "abcd"] + [("elsewhere", "a", [99], [9])],
            ("shop", "elsewhere"),
        )
        later = example(
            [
                ("shop", "a", [99], [9]),
                ("shop", "b", [99, 100], [9]),
                ("shop", "c", [99], [9, 10]),
            ]
        )
        data = f.analyze({DAY: before, DAY + timedelta(days=3): later})
        self.assertEqual(data["returns"]["1"]["support"]["no_day"], 5)
        self.assertEqual(data["returns"]["7"]["support"]["outside"], 6)
        status = data["returns"]["3"]["support"]
        for k in (
            "missing",
            "no_branch",
            "ambiguous_price",
            "ambiguous_end",
            "valid",
            "outside",
        ):
            self.assertEqual(status[k], 1)
        self.assertEqual(data["returns"]["3"]["pairs"]["groups"], 6)

    def test_pinned_counts_and_reject_inconsistent_evidence(self):
        with patch.object(
            f.source, "load", side_effect=AssertionError("raw file access")
        ):
            report = f.read()
        chains = report["chains"]
        self.assertEqual(sum(x["summary"]["selected"] for x in chains.values()), 180559)
        self.assertEqual(
            sum(x["returns"]["7"]["branch"]["item_valid"] for x in chains.values()),
            75246,
        )
        for mode, key in (
            ("branch", "split_checks"),
            ("pairs", "item_valid"),
            ("support", "missing"),
        ):
            bad = deepcopy(report)
            bad["chains"]["bareket"]["returns"]["1"][mode][key] += 1
            with self.assertRaises(ValueError):
                f.validate(bad)
        report["credit"]["license"] = "unknown"
        with self.assertRaises(ValueError):
            f.validate(report)
