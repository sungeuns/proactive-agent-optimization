"""Timing comparisons require completed work and a matching independent ledger."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_partial_speed as audit

run = audit.run


class TimingRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = audit.read()

    def test_held_batches_contribute_neither_times_nor_ratios(self):
        with (
            patch.object(run.base, "issue", side_effect=AssertionError),
            patch.object(run, "measure", side_effect=AssertionError),
        ):
            summary = audit.summarize(self.doc)
        for name, count in {
            "none": 300,
            "other": 300,
            "one": 300,
            "ten": 270,
            "all": 0,
        }.items():
            row = summary[name]
            self.assertEqual(row["partial"]["completed"], 6)
            self.assertEqual(row["partial"]["reviews"], count)
            self.assertGreater(row["partial"]["wall_ms"], 0)
            if name in ("none", "other"):
                self.assertEqual(row["batch"]["reviews"], count)
                self.assertEqual(row["batch_over_partial"]["pairs"], 6)
            else:
                self.assertEqual(
                    row["batch"], {"completed": 0, "held": 6, "reviews": 0}
                )
                self.assertNotIn("batch_over_partial", row)

    def test_even_plausible_timing_change_breaks_pin(self):
        doc = deepcopy(self.doc)
        doc["cases"][0]["methods"]["partial"]["visit"][0] += 1
        with patch.object(audit, "FILE") as f:
            f.read_bytes.return_value = audit.canonical(doc)
            with self.assertRaises(ValueError):
                audit.read()

    def test_semantic_checks_survive_removal_of_file_pin(self):
        for path, value in (
            (("environment", "synchronous"), 1),
            (("sources", "plan"), "0" * 64),
            (("cases", 0, "round"), False),
            (("cases", 5, "order"), ["batch", "partial"]),
            (("cases", 2, "price_sheets"), self.doc["cases"][1]["price_sheets"]),
            (("cases", 0, "methods", "partial", "visit"), [1, True]),
            (("cases", 1, "methods", "batch", "visit"), [0, 1]),
            (
                ("cases", 2, "methods", "batch"),
                {"status": "hold", "reviews": 0, "visit": [1, 1]},
            ),
            (("cases", 2, "methods", "partial", "missing"), 0),
            (("cases", 3, "methods", "partial", "reviews"), 50),
            (("cases", 3, "methods", "partial", "digest"), "1" * 64),
            (("cases", 4, "methods", "partial", "repeat"), 1),
        ):
            doc = deepcopy(self.doc)
            node = doc
            for step in path[:-1]:
                node = node[step]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.groups(doc)

    def test_median_is_paired_and_ignores_holds(self):
        def ok(wall):
            return {"status": "ok", "visit": [wall, 1], "reviews": 1}

        rows = [
            {"batch": ok(a), "partial": ok(b)} for a, b in ((10, 1), (2000, 20), (8, 4))
        ]
        rows.append({"batch": {"status": "hold", "reviews": 0}, "partial": ok(100)})
        stats = audit.statistics(rows)
        self.assertEqual(
            stats["batch_over_partial"],
            {"pairs": 3, "min": 2, "median": 10, "max": 100},
        )
        self.assertEqual(stats["batch"]["wall_ms"], 10 / 1e6)


class Miniature(unittest.TestCase):
    def test_filter_after_publication_preserves_other_rows_and_original_clock(self):
        start, end, first, full, users, truth = run.base.issue(None, 3, 0)
        self.assertEqual(run.exclude(full, set()), full)
        for skus in ({"SKU0003"}, {"SKU0000", "SKU0001", "SKU0002"}):
            with self.assertRaises(ValueError):
                run.exclude(full, skus)
        last = run.exclude(full, {"SKU0002"})
        doc = run.one.merchant.parse(full)
        doc[-1].pop()
        self.assertEqual(run.one.merchant.parse(last), doc)
        self.assertEqual(set(truth), {"a0000", "a0002"})
        expected = {"a0000": truth["a0000"]}
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(
                run.base, "timed", side_effect=lambda fn: (fn(), [1, 1])
            ) as timed,
        ):
            for arm in ("batch", "partial"):
                got = run.trial(
                    arm,
                    Path(folder).resolve() / arm,
                    start,
                    end,
                    first,
                    last,
                    users,
                    expected,
                    {"a0002"},
                )
                if arm == "batch":
                    self.assertEqual(got, {"status": "hold", "reviews": 0})
                    timed.assert_not_called()
                else:
                    self.assertEqual(
                        got["digest"], audit.digest(audit.canonical(expected))
                    )
                    self.assertEqual(
                        (got["reviews"], got["missing"], got["repeat"]), (1, 1, 0)
                    )
                    timed.assert_called_once()
