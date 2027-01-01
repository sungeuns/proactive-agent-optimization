"""Cadence controls, independent phase enumeration, censoring and deduplication."""

import itertools
import json
import unittest
from unittest.mock import patch

from optional import catch_renew_cadence as study


class Cadence(unittest.TestCase):
    def test_first_discount_only_and_stop_after_first_gap(self):
        events = [{1: -2}, {1: 1, 2: 1}, {1: -5, 2: 0}, {1: 2, 2: 3}, {}, {1: 2, 2: 2}]
        with (
            patch.object(study.cal, "metadata", return_value=events),
            patch.object(
                study.cal, "read", side_effect=lambda event, audit, data: event
            ),
        ):
            paths, _ = study.load(study.cal)
        self.assertEqual(paths, {1: [1, -5, 2, 0], 2: [1, 0]})

    def test_multiple_price_changes_are_one_episode(self):
        data = study.summarize([[2, 1, -7, 1, 2, 3, -9, 3, -5]])
        self.assertEqual(data["stats"]["eligible"], 2)
        self.assertEqual(data["stats"]["same"], 2)
        methods = data["cases"]["1"]["methods"]
        self.assertEqual(methods["seller"]["hit"], 2)
        self.assertEqual(methods["changed"]["hit"], 1)
        self.assertEqual(methods["changed"]["repeat"], 1)
        self.assertEqual(methods["changed"]["outside"], 1)

    def test_censoring_does_not_credit_partial_runs(self):
        data = study.summarize([[2, -3, 2], [2, -3, 2, 0], [1, 1, 0], [3, -1, 2, -1]])
        stats = data["stats"]
        self.assertEqual(
            (stats["end_partial"], stats["gap_partial"], stats["gap"]), (1, 1, 2)
        )
        self.assertEqual((stats["closed"], stats["eligible"]), (1, 0))
        self.assertEqual(data["cases"]["1"]["methods"]["seller"]["partial"], 2)

    def test_unobserved_normal_change_can_mislead_local_agent(self):
        data = study.summarize([[1, -5, -1, 2, -6]])
        methods = data["cases"]["2"]["methods"]
        self.assertEqual(methods["local"]["outside"], 1)
        self.assertEqual(methods["seller"]["hit"], 0)

    def test_exhaustive_all_offsets_against_independent_run_labels(self):
        for interior in itertools.product((1, 2, -1, -4), repeat=5):
            prices = (1, *interior, -1)
            doc = study.summarize([prices])
            study.validate(doc, len(prices))
            runs = {}
            for sale, indices in itertools.groupby(
                range(len(prices)), key=lambda i: prices[i] > 0
            ):
                group = list(indices)
                if sale and group[0]:
                    regular = -prices[group[0] - 1]
                    runs[group[0]] = {i for i in group if prices[i] < regular}
            self.assertEqual(
                doc["stats"]["eligible"], sum(bool(row) for row in runs.values())
            )
            for step in study.STEPS:
                hits = 0
                for phase in range(step):
                    visits = set(range(phase + 1, len(prices), step))
                    hits += sum(bool(indices & visits) for indices in runs.values())
                detail = doc["cases"][str(step)]
                self.assertEqual(hits, detail["reachable"])
                self.assertEqual(hits, detail["methods"]["seller"]["hit"])

    def test_corrupt_totals_rejected(self):
        for modify in (
            lambda r: r["stats"].update(eligible=False),
            lambda r: r["stats"].update(gap_partial=10**9),
            lambda r: r["cases"]["7"]["methods"]["seller"].update(outside=1),
            lambda r: r["cases"]["1"].update(reachable=0),
            lambda r: r["cases"]["4"]["methods"].pop("drop"),
        ):
            doc = json.loads(study.FILE.read_bytes())
            modify(doc["panels"]["summer"]["regions"]["us"])
            with self.assertRaises(ValueError):
                study.report(doc)

    def test_no_visit_during_one_plate_offer_cannot_be_rescued(self):
        result = study.summarize([[2, -4, 2, -4]])
        for step in study.STEPS:
            case = result["cases"][str(step)]
            self.assertEqual(case["visited"], 1)
            self.assertEqual(case["same_sample_equal"], 1)
            self.assertEqual(case["methods"]["seller"]["same_hit"], 1)
            self.assertEqual(case["methods"]["local"]["same_hit"], int(step == 1))

    def test_observed_panels_totals_and_small_or_negative_advantage(self):
        result = study.verify()
        total = result["overall"]
        self.assertEqual(
            tuple(total["stats"][key] for key in study.STATS),
            (209230, 169, 11107665, 15323, 15323, 11068, 10700, 1, 10700, 1),
        )
        for name, expected in (
            ("summer", (203565, 202213, 203367)),
            ("autumn", (7200, 4682, 6928)),
            ("overall", (210765, 206895, 210295)),
        ):
            methods = result[name]["cases"]["14"]["methods"]
            self.assertEqual(
                tuple(methods[k]["hit"] for k in ("seller", "local", "union")), expected
            )
        dense = total["cases"]["1"]["methods"]
        self.assertEqual(dense["seller"], dense["local"])
        sparse = total["cases"]["14"]["methods"]
        self.assertEqual(sparse["union"]["outside"], 19661)
        self.assertEqual(sparse["union"]["repeat"], 1310)
        self.assertLess(sparse["seller"]["hit"] / 14, dense["local"]["hit"])
