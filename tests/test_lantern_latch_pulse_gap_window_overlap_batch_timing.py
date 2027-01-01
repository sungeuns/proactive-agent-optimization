"""Check the paired timing audit and four readers without the annual fuel archive."""

import io
import json
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_batch as audit
from optional import lantern_latch_pulse_gap_window_overlap_batch_kit as kit

run = audit.run
feed = run.feed


class TimingRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = audit.read()

    def test_changed_but_well_formed_measurement_rejected_by_pin(self):
        doc = deepcopy(self.doc)
        doc["cases"][3]["methods"]["batch"]["visit"][0] += 1
        with patch.object(audit, "FILE") as f:
            f.read_bytes.return_value = audit.canonical(doc)
            with self.assertRaises(ValueError):
                audit.read()

    def test_grouped_ticket_counts_and_missing_comparisons(self):
        with (
            patch.object(feed, "fuel", side_effect=AssertionError),
            patch.object(run, "measure", side_effect=AssertionError),
        ):
            summary = audit.summarize(self.doc)
        for panel, counts in (
            ("diesel", [10, 0, 1, 10, 263]),
            ("example", [300, 6, 30, 300, 6000]),
        ):
            rows = summary[panel]
            self.assertEqual(
                [rows[f"{size}/{n}"]["tickets"] for size, n in run.PAIRS], counts
            )
            for label, stats in rows.items():
                self.assertEqual(stats["rounds"], 6)
                if label == "2000/2000":
                    self.assertEqual(stats["ratios"], {})
                    self.assertEqual(set(stats["methods"]), {"batch"})
                else:
                    self.assertEqual(set(stats["methods"]), set(run.ARMS))
                    self.assertEqual(set(stats["ratios"]), set(run.ARMS) - {"batch"})

    def test_median_of_paired_ratios_and_inclusive_boundaries(self):
        # Invented input deliberately gives a different ratio of marginal medians.
        rows = [deepcopy(self.doc["cases"][3]) for _ in range(3)]
        for row, baseline, batch in zip(rows, [10, 2000, 8], [1, 20, 4], strict=True):
            row["methods"]["separate"]["visit"] = [baseline * 1000000, 500000]
            row["methods"]["batch"]["visit"] = [batch * 1000000, 100000]
        stats = audit.statistics(rows)
        self.assertEqual(
            stats["ratios"]["separate"],
            {"median": 10, "min": 2, "max": 100, "ge10": 2, "ge100": 1},
        )
        self.assertEqual(stats["methods"]["batch"]["wall_ms"], 4)
        self.assertEqual(stats["methods"]["separate"]["cpu_ms"], 0.5)
        for row, delta in zip(rows, (-1, 0, 1), strict=True):
            row["methods"]["batch"]["visit"][0] = 1370000000 + delta
        self.assertEqual(audit.statistics(rows)["methods"]["batch"]["over_1370"], 2)

    def test_semantic_mutations_rejected_without_pin(self):
        for path, value in (
            (("sources", "plan"), "0" * 64),
            (("environment", "synchronous"), 0),
            (("cases", 3, "order"), list(run.ARMS)),
            (("cases", 3, "end"), 1747040401),
            (("cases", 3, "price_sheets", 0, 1), "0" * 64),
            (("cases", 3, "price_sheets", 0, 0), 0),
            (("cases", 3, "methods", "open", "digest"), "1" * 64),
            (("cases", 3, "methods", "indexed", "db"), 4096 * 101),
            (("cases", 3, "methods", "batch", "visit", 1), True),
            (("cases", 3, "methods", "separate", "replay", 0), 0),
            (("cases", 3, "methods", "batch", "init"), [10]),
            (("cases", 5, "reviews"), 49),
        ):
            doc = deepcopy(self.doc)
            target = doc
            for key in path[:-1]:
                target = target[key]
            self.assertNotEqual(target[path[-1]], value)
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.groups(doc)
        # All arms agree on the wrong reviews. The independent ledger must still win.
        doc = deepcopy(self.doc)
        row = doc["cases"][5]
        row["expected"] = "0" * 64
        for method in row["methods"].values():
            method["digest"] = row["expected"]
        with self.assertRaises(ValueError):
            audit.groups(doc)


class Miniature(unittest.TestCase):
    def test_carried_prices_use_only_current_and_prior_reports(self):
        last = 1747040400 - feed.EPOCH
        first = last - 34 * 3600
        series = [
            (
                [first, first + 1, last - 7200, last, last + 1],
                [1500, 1502, 1505, 1504, 1600],
            )
        ]
        label, times, items, caps = feed.samples(series, 1, 0)
        self.assertEqual(label, "Diesel")
        self.assertEqual(times, list(range(1747040400 - 34 * 3600, 1747040401, 3600)))
        self.assertEqual(
            items, [["SKU0000", [1500] + [1502] * 31 + [1505, 1505, 1504]]]
        )
        self.assertEqual(caps, [1504])
        self.assertEqual(feed.samples(None, 1, 5)[1][-1], 1747040400 + 35 * 86400)
        for panel, size, trial in (
            (series, 2, 0),
            (None, 2001, 0),
            (None, True, 0),
            (None, 1, 6),
            ([([first + 1], [1500])], 1, 0),
        ):
            with self.subTest(size=size, trial=trial), self.assertRaises(ValueError):
                feed.samples(panel, size, trial)

    def test_real_publisher_and_four_readers_on_three_watches(self):
        def untimed(fn, *args):
            return fn(*args), [1, 1]

        with (
            patch.object(feed, "fuel", side_effect=AssertionError),
            patch.object(run, "timed", untimed),
            tempfile.TemporaryDirectory() as tmp,
        ):
            start, end, first, last, users, truth = run.issue(None, 3, 0)
            self.assertEqual((start, end), (1747040400 - 7200, 1747040400))
            self.assertEqual(
                run.one.merchant.parse(first)[2][2:],
                run.one.merchant.parse(last)[2][:-2],
            )
            ticket = run.one.view(
                "review", observed=end, over_at=end - 3600, total=99000
            )
            self.assertEqual(truth, {"a0000": ticket, "a0002": ticket})
            original = run.one.observation
            for arm in run.ARMS:
                root = Path(tmp).resolve() / arm
                result = run.trial(arm, root, users, truth, (start, end, first, last))
                self.assertEqual(result["digest"], audit.digest(audit.canonical(truth)))
                self.assertEqual(
                    len(list(root.glob("*.db"))), 1 if arm == "batch" else 3
                )
                self.assertIs(run.one.observation, original)

    def test_packaged_commands_and_cart_replay(self):
        raw = kit.build()
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(archive.read("START.ko.md"), kit.GUIDE.read_bytes())
            self.assertEqual(
                json.loads(archive.read("private/watches.json")), kit.WATCHES
            )
            self.assertFalse(any(name.endswith(".db") for name in archive.namelist()))
        kit.verify(raw)
