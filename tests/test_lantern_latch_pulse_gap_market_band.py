"""Public opening totals, inclusive boundaries and private receiver accounting."""

import shutil
import subprocess
import unittest
from fractions import Fraction
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_market_band as m


class MarketBand(unittest.TestCase):
    def test_floor_and_strict_old_across_cent_boundaries(self):
        for reference in (*range(1, 38), 100, 101, 2003, 10**11 + 1):
            cutoffs = [Fraction(reference * (100 - p), 100) for p in range(1, 11)]
            for threshold in cutoffs:
                for new in range(max(1, int(threshold) - 1), int(threshold) + 2):
                    old = new + 1
                    expected = tuple(
                        i for i, v in enumerate(cutoffs, 1) if new <= v < old
                    )
                    self.assertEqual(m.crosses(reference, old, new), expected)
        self.assertNotIn(5, m.crosses(100, 95, 94))
        self.assertIn(5, m.crosses(100, 96, 95))

    def test_broad_drop_not_duplicated_and_unsupported_cap_may_be_invisible(self):
        edits = [(1, 0, 101, 90), (2, 1, 94, 93), (3, 1, 96, 95), (4, 2, 130, 110)]
        selected, visible = m.filter_drops(edits, [100] * 3)
        self.assertEqual(selected["all"], edits)
        self.assertEqual(selected["wide"], edits[:3])
        self.assertEqual(selected["band"], [edits[0], edits[2]])
        self.assertEqual(selected["exact"], [edits[0], edits[2]])
        self.assertEqual(visible["band"][6], 1)
        self.assertEqual(visible["all"][6], 2)
        self.assertEqual(visible["exact"][4], 2)

    def test_qualified_seconds_only_and_post_hoc_catalog_classification(self):
        groups = {k: m.blank() for k in m.COHORTS["all"]}
        first = (
            0,
            [(1, 1000, 2000, 3000)],
            168,
            0,
            0,
            95,
            [(5, 110, 106), (1000, 106, 95)],
        )
        second = (0, [], 168, 0, 0, 95, [(1000, 110, 96)])
        quiet = (168, [], 0, 0, 0, 95, [])
        for cohort, refs in [
            ([first, second], [100, 100]),
            ([second], [100]),
            ([quiet], [100]),
        ]:
            m.process(groups, cohort, refs)
        doc = {"panels": {"2014": groups}}
        for name, n in (("all", 3), ("active", 2), ("eligible", 1)):
            t = m.totals(doc, cohort=name)
            a = t["arms"]
            self.assertEqual(t["catalogs"], n)
            self.assertEqual(t["episodes"], 1)
            self.assertEqual(a["all_c28"]["sent"], 2 + (n > 1))
            self.assertEqual(a["exact_c28"]["sent"], 1)
            self.assertEqual(a["band_c28"]["sent"], 1 + (n > 1))
            self.assertEqual(a["band_c28"]["requests"], n + 1)
            self.assertEqual(a["band_c28"]["within3h"], 1)
            self.assertEqual(a["hours_3"]["requests"], n * 57)
            self.assertEqual(a["hours_1"]["requests"], n * 169)

    @unittest.skipUnless(shutil.which("g++"), "optional raw replay toolchain")
    def test_real_opening_is_not_reconstructed_from_the_rounded_cap(self):
        # Both opening totals (20,21) give the exact same private cap (19).
        # A 21-to-20 drop crosses the 4% cutoff only for the second opening.
        def fixture(first, width, n):
            for sku, total in [("shoe", 20), ("bag", 21)]:
                for t in range(n + 2):
                    when = (first * 24 - 1 + t) * 3600 + 5
                    price = total if t < n else 21 if t == n else 20
                    fields = [
                        sku,
                        str(when),
                        "store",
                        f"0.{price}",
                        "-",
                        "-",
                        "-",
                        "0",
                        "-",
                        "-",
                        "-",
                        "-",
                        "yes",
                        "no",
                    ]
                    yield "\t".join(fields + ["-"] * (width - 14)) + "\n"

        raw = "".join(fixture(16377, 14, 672)) + "".join(fixture(16659, 16, 336))
        with TemporaryDirectory() as tmp:
            output = subprocess.check_output(
                [m.compile_reducer(tmp)], input=raw, text=True
            )
        for text in output.split("NEXT\n"):
            [(group, refs)] = m.parse(text, "2015")
            self.assertEqual(refs, [20, 21])
            self.assertEqual([row[5] for row in group], [19, 19])
            groups = {k: m.blank() for k in m.COHORTS["all"]}
            m.process(groups, group, refs)
            topics = groups["other"]["topics"]
            self.assertEqual(
                [topics[k]["frames"] for k in ("all", "band", "exact")], [2, 1, 0]
            )

    def test_paired_targets_are_not_rounded_and_zero_denominator_never_passes(self):
        row = {"operations": 10, "both_within3h": 95, "both_bracketed3h": 94}
        baseline = {"operations": 1000, "within3h": 100, "bracketed3h": 100}
        self.assertEqual(
            m.compare(row, baseline, True),
            {"same95": True, "strict95": False, "tenfold": True, "hundredfold": True},
        )
        baseline.update(operations=999, within3h=0)
        self.assertFalse(m.compare(row, baseline, True)["hundredfold"])
        self.assertFalse(m.compare(row, baseline, True)["same95"])

    def test_pinned_all_drops_match_previous_controls_and_actual_delivery(self):
        doc = m.read()
        old = m.limit.read()
        for year in m.YEARS:
            for cohort in m.COHORTS:
                t = m.totals(doc, year, cohort)
                for cap in (28, 56):
                    original = t["arms"]["all_c" + str(cap)]
                    for name in m.TOPICS:
                        x = t["arms"][name + "_c" + str(cap)]
                        for k in (
                            "within3h",
                            "found",
                            "requests",
                            "both_within3h",
                            "both_bracketed3h",
                            "cap_missed",
                        ):
                            self.assertEqual(x[k], original[k])
                        self.assertEqual(x["operations"], x["requests"] + x["sent"])
                        self.assertEqual(t["topics"][name]["visible"][4], t["episodes"])
                    if cohort != "eligible":
                        previous = m.limit.totals(old, year, active=cohort == "active")
                        prior = previous["arms"][m.limit.name(0, 10, cap)]
                        self.assertEqual({k: original[k] for k in prior}, prior)
        doc["panels"]["2015"]["eligible"]["topics"]["exact"]["visible"][4] += 1
        with self.assertRaises(ValueError):
            m.check(doc)

    def test_band_coverage_does_not_transfer_to_all_caps_or_catalog_subsets(self):
        doc = m.read()
        for year in m.YEARS:
            active = m.totals(doc, year)
            a = active["arms"][m.PRIMARY]
            for grid in ("vs_hourly", "vs_3h"):
                self.assertTrue(a[grid]["same95"] and a[grid]["strict95"])
                self.assertTrue(a[grid]["tenfold"])
                self.assertFalse(a[grid]["hundredfold"])
            topics = active["topics"]
            self.assertLess(topics["band"]["visible"][0], topics["all"]["visible"][0])
            self.assertEqual(topics["wide"]["visible"], topics["all"]["visible"])
            eligible = m.totals(doc, year, "eligible")["arms"][m.PRIMARY]
            self.assertEqual(eligible["vs_3h"]["tenfold"], year == "2015")
            self.assertEqual(eligible["within3h"], a["within3h"])
