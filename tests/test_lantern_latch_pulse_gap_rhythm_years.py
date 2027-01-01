"""Unseen-year format, sampling, price-scale and paired policy checks."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_rhythm_years as study


class Years(unittest.TestCase):
    def test_sample_retains_first_twenty_in_file_order_after_integer_normalization(
        self,
    ):
        raw = [([100], [v * 1000]) for v in range(1300, 1321)]
        with patch.object(study.field, "histories", return_value=raw) as histories:
            selected = study.sample("2020")
            self.assertEqual(selected, [([100], [v]) for v in range(1300, 1320)])
            self.assertEqual(
                histories.call_args.args[:2], ("2020", study.YEARS["2020"])
            )
        with (
            patch.object(study.field, "histories", return_value=raw[:19]),
            self.assertRaises(ValueError),
        ):
            study.sample("2018")

    def test_quiet_first_group_is_retained_and_final_partial_group_counts(self):
        # The only crossing occurs in the partial second catalog in week four.
        paths = [([study.base.ENROLL], [1300]) for _ in range(20)]
        paths.append(
            (
                [study.base.ENROLL, study.base.START + 4 * 604800 + 10 * 3600],
                [1300, 1280],
            )
        )
        with (
            patch.object(study, "price_format", return_value={}),
            patch.object(study, "histories", return_value=paths),
        ):
            p = study.panel("2018")
        self.assertEqual((p["counts"]["catalogs"], p["counts"]["episodes"]), (2, 1))
        self.assertEqual(p["first20"]["counts"]["episodes"], 0)
        self.assertEqual(p["rows"]["1"]["ok"]["public"]["within3h"], 1)
        self.assertEqual(p["first20"]["rows"]["1"]["ok"]["requests"], 160)

    def test_separate_and_combined_by_year_no_double_count(self):
        doc = study.read()
        for year, n, catalogs, count, baseline, policy, found in (
            ("2018", 890, 45, 48, 10, 15, 33),
            ("2020", 1471, 74, 2657, 454, 1291, 2578),
        ):
            t = study.totals(doc, selected=(year,))
            self.assertEqual(
                (t["stations"], t["catalogs"], t["episodes"]), (n, catalogs, count)
            )
            self.assertEqual(t["arms"]["mid"]["within3h"], baseline)
            self.assertEqual(t["arms"]["public"]["within3h"], policy)
            self.assertEqual(t["arms"]["public"]["found"], found)
        together = study.totals(doc)
        self.assertEqual((together["requests"], together["episodes"]), (19040, 2705))
        self.assertEqual(together["arms"]["hindsight"]["phase_counts"][9], 2380)
        self.assertEqual(together["arms"]["hindsight"]["within3h"], 1343)
        # 10:30 was chosen by the previous six-year comparison.
        self.assertEqual(
            sum(
                p["rows"]["1"]["ok"]["fixed"][10]["within3h"]
                for p in doc["panels"].values()
            ),
            1342,
        )

    def test_separate_application_subset_and_outages(self):
        doc = study.read()
        for year, entries, baseline, public in (("2018", 0, 0, 0), ("2020", 37, 6, 7)):
            t = study.totals(doc, selected=(year,), sample=True)
            self.assertEqual(
                (t["stations"], t["episodes"], t["requests"]), (20, entries, 160)
            )
            self.assertEqual(
                (t["arms"]["mid"]["within3h"], t["arms"]["public"]["within3h"]),
                (baseline, public),
            )
        for k, ok, lost in ((1, 1306, 1113), (2, 1371, 1157), (4, 1721, 1450)):
            a = study.totals(doc, k)
            b = study.totals(doc, k, True)
            self.assertEqual(a["requests"], b["requests"])
            self.assertEqual(b["failed"], 3332 * k)
            self.assertEqual(
                (a["arms"]["public"]["within3h"], b["arms"]["public"]["within3h"]),
                (ok, lost),
            )

    def test_reject_corrupt_units_nested_counts_and_subset_leakage(self):
        doc = study.read()
        for keys in (
            ("format", "minimum"),
            ("support", "selected"),
            ("first20", "counts", "catalogs"),
            ("rows", "4", "ok", "requests"),
            ("first20", "rows", "1", "ok", "fixed", 0, "found"),
        ):
            bad = deepcopy(doc)
            target = bad["panels"]["2018"]
            for k in keys[:-1]:
                target = target[k]
            target[keys[-1]] = 10**6
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                study.check(bad)
