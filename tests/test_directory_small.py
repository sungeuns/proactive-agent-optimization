"""Verify fixed-budget decisions, separate first-gap labels and actual gzip charges."""

import gzip
import json
import unittest
from collections import Counter
from unittest.mock import patch

from optional import directory_small as trial


def size(rows):
    return len(
        gzip.compress(
            json.dumps(rows, separators=(",", ":")).encode(), compresslevel=6, mtime=0
        )
    )


class SmallPortfolio(unittest.TestCase):
    def test_board_has_unwatched_products_and_no_filtering_by_user(self):
        before = {2: {1: 100, 2: 100}, 3: {1: 90}, 4: {1: 120}}
        after = {2: {1: 100, 2: 99}, 3: {1: 80}, 4: {1: 130}}
        rates = trial.costs(before, after, {2: 1, 3: 2, 4: 1}, before)
        self.assertEqual(rates.all, size([[2, 2, 99], [3, 1, 80]]))
        self.assertEqual(rates.group[1], size([[2, 2, 99]]))
        self.assertEqual(rates.group[2], size([[3, 1, 80]]))
        self.assertEqual(rates.group[0], size([]))
        self.assertEqual(rates.shops[2], size([[2, 1, 100], [2, 2, 99]]))
        self.assertEqual(trial.matches({2: {1: 100}}, rates.lower), {2: set()})

    def test_cost_after_gap_uses_only_last_known_positive(self):
        before = {3: {7: 100}}
        after = {2: {1: 80, 2: 95, 3: 15}, 3: {7: 90}}
        last = {2: {1: 100, 2: 95}, 3: {7: 100}}
        fees = trial.costs(before, after, {2: 1, 3: 1}, last)
        self.assertEqual(fees.lower, {3: {7: 90}})
        self.assertEqual(fees.recovered, {2: {1: 80}})
        self.assertEqual(fees.extra_all, size([[[3, 7, 90]], [[2, 1, 80]]]))
        self.assertEqual(fees.extra_group[1], fees.extra_all)

    def test_first_crossing_is_not_repeated(self):
        enrolled = {1: {1: 100, 2: 100}}
        data = [enrolled] * trial.transfer.SPLIT + [
            {1: {1: 91}},
            {1: {1: 90, 2: 80}},
            {1: {1: 50, 2: 50}},
        ]
        fees = [
            trial.costs(data[i - 1], data[i], {1: 0}, enrolled)
            for i in range(trial.transfer.SPLIT - 1, len(data))
        ]
        records = trial.labels(enrolled, data, fees)
        self.assertEqual(records[1].hits, {})
        self.assertEqual(records[2].hits, {1: 1})
        self.assertEqual(records[2].gaps, {1: 1})
        self.assertEqual(records[2].marked, {1: {1}})
        self.assertEqual(records[2].recovered, {1: {2}})
        self.assertEqual(records[3].hits.total(), 0)
        self.assertEqual(records[3].gaps.total(), 0)

    def test_no_price_read_after_last_budget_slot_and_stop_after_success(self):
        before = {1: {5: 100}}
        after = {1: {5: 90}}
        reader = trial.lab.ActiveReader(before, {1: 1.0})
        self.assertEqual(
            trial.choose(reader, [1], 1, "prices", {1: {5}}, {}), (set(), 1)
        )
        self.assertEqual(trial.choose(reader, [1], 1, "direct", {}, {}), ({1}, 0))
        self.assertEqual(trial.choose(reader, [1], 5, "only", {}, {}), (set(), 1))
        reader.observe({1}, {1: set(after[1])})
        self.assertEqual(
            trial.choose(reader, [1], 2, "prices", {1: {5}}, {}), (set(), 0)
        )

    def test_immediate_changes_first_and_lag_charged_at_older_size(self):
        enrolled = {1: {1: 100}, 2: {1: 100}}
        reader = trial.lab.ActiveReader(enrolled, {1: 2.0, 2: 1.0})
        self.assertEqual(
            trial.choose(reader, [1, 2], 2, "resume", {2: {1}}, {1: {1}}), ({2}, 1)
        )
        self.assertEqual(
            trial.choose(reader, [1, 2], 3, "resume", {2: {1}}, {1: {1}}), ({1, 2}, 1)
        )
        source = [enrolled] * trial.transfer.SPLIT + [{1: {1: 100}, 2: {1: 90}}]
        fees = [trial.costs(source[-2], v, {1: 0, 2: 0}, enrolled) for v in source[-2:]]
        with patch.object(trial, "CAPS", (2,)):
            _, results = trial.run(enrolled, {1: 2.0, 2: 1.0}, source, fees, 0, 123)
        rows = results["2"]
        self.assertEqual(rows["late"]["board_bytes"], size([]))
        self.assertEqual(rows["late"]["hits"], 0)
        self.assertEqual(rows["prices"]["board_bytes"], size([[2, 1, 90]]))
        self.assertEqual(rows["prices"]["hits"], 1)
        self.assertEqual(rows["prices"]["shop_bytes"], size([[2, 1, 90]]))
        self.assertEqual(rows["prices"]["reads"], 2)

    def test_prefix_and_checksum(self):
        pop = {s: {i: 100 for i in range(20)} for s in range(50)}
        small, large = [trial.portfolio(pop, k, 123) for k in (5, 500)]
        self.assertEqual(sum(map(len, small.values())), 5)
        self.assertTrue(
            all(items.items() <= large[s].items() for s, items in small.items())
        )
        data = json.loads(trial.REPORT.read_bytes())
        trial.verify(data)
        data["2025-10"]["group"]["20"]["arms"]["2"]["prices"]["shop_bytes"] += 1
        with self.assertRaises(ValueError):
            trial.verify(data)

    def test_paid_totals_and_gap_penalty(self):
        reports = json.loads(trial.REPORT.read_bytes())
        rows = [m["group"]["20"] for m in reports.values()]
        self.assertEqual(sum(p["population"]["hits"] for p in rows), 400)
        self.assertEqual(sum(p["population"]["gaps"] for p in rows), 43)
        setup = sum(p["population"]["setup"] for p in rows)
        for arm, hits, gaps, body in (
            ("direct", 258, 34, 1991385),
            ("only", 400, 1, 1118158),
            ("resume", 400, 43, 1541726),
        ):
            totals = sum((Counter(p["arms"]["8"][arm]) for p in rows), Counter())
            self.assertEqual((totals["hits"], totals["gaps"]), (hits, gaps))
            self.assertEqual(setup + totals["board_bytes"] + totals["shop_bytes"], body)
        reports["2026-10"]["group"]["20"]["arms"]["8"]["resume"]["reads"] = 10**8
        with self.assertRaises(ValueError):
            trial.verify(reports)

    def test_first_measured_cap_with_fewer_total_bytes(self):
        months = json.loads(trial.REPORT.read_bytes()).values()
        for pool, expected in (
            ("group", [None, 8, 8, 16]),
            ("scattered", [None, None, 64, 64]),
        ):
            for n, first in zip(trial.SIZES, expected, strict=True):

                def saves(cap, pool=pool, n=n):
                    rows = [p[pool][str(n)]["arms"][str(cap)] for p in months]
                    return (
                        sum(
                            a["only"]["shop_bytes"]
                            + a["only"]["board_bytes"]
                            - a["direct"]["shop_bytes"]
                            for a in rows
                        )
                        < 0
                    )

                self.assertEqual(next((c for c in trial.CAPS if saves(c)), None), first)


if __name__ == "__main__":
    unittest.main()
