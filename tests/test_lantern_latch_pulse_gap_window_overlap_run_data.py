"""Two synthetic retail streams must yield the same anonymous weekly rows."""

import shutil
import subprocess
import unittest
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_run_data as data


def synthetic(year):
    date = (11, 2) if year == 2014 else (8, 16)
    anchor = int(datetime(year, *date, 23, tzinfo=timezone.utc).timestamp())
    rows = []

    def offer(sku, hour, price="90.01", fee="10", flag="no", after=0):
        fields = [
            sku,
            str(anchor + hour * 3600 + after),
            "PrivateSeller",
            price,
            "",
            "",
            "",
            fee,
            "",
            "",
            "",
            "",
            flag,
            "yes",
        ]
        if year == 2015:
            fields.extend(("ignored", "ignored"))
        rows.append("\t".join(fields) + "\n")

    # Absent for all but the anchor. The all-available cohort keeps this row.
    offer("Unused", 0)
    # No training history. Preserve order and use the 95.00 delivered threshold.
    offer("Partial", 0)
    offer("Partial", 673, "85.01")
    offer("Partial", 673, "85", after=1)
    offer("Partial", 674, "85")
    offer("Partial", 675, "84", fee="11")
    offer("Partial", 676, "85", flag="yes")
    offer("Partial", 677, "85")
    offer("Partial", 677, "86")
    offer("Partial", 678, "85")
    # Invalid anchor excludes the row from both groups.
    offer("Invalid", 0, fee="-1")
    offer("Invalid", 673)
    # Retain a trained watch to ensure the original filter still runs too.
    for hour in range(674):
        offer("Trained", hour)
    offer("Trained", 674, "85")
    return "".join(rows).encode("ascii")


class RetailCohorts(unittest.TestCase):
    @unittest.skipUnless(shutil.which("g++"), "Needs C++17 for synthetic TSV input")
    def test_equivalent_panels_without_a_training_requirement(self):
        measured = []
        for year in (2014, 2015):
            with TemporaryDirectory() as tmp:
                exe = data._compile(year, tmp)
                out = subprocess.check_output([exe], input=synthetic(year))
            self.assertNotIn(b"PrivateSeller", out)
            (locked, group), (meta, shops) = data._decode(out)
            self.assertEqual(group, [["HL".ljust(168, "-")]])
            self.assertEqual(locked["registered"], 1)
            self.assertEqual(locked["train_pairs"], 672)
            self.assertEqual(shops, [["-" * 168, "HL---L".ljust(168, "-"), *group[0]]])
            self.assertEqual(meta["anchors"], 4)
            self.assertEqual(meta["valid"], 3)
            self.assertEqual(meta["registered"], 3)
            self.assertEqual(meta["fee_mismatch"], 1)
            self.assertEqual(meta["episodes"], 2)
            measured.append(out)
        self.assertEqual(measured[0], measured[1])

    def test_invalid_source_year(self):
        for value in (2014.0, True, "2015", 2016):
            with self.assertRaises(ValueError):
                data.load(value)
            with self.assertRaises(ValueError):
                data.unit(value)

    def test_2014_must_reproduce_original_locked_counts(self):
        previous = data.first.read()["retail"]["source"]
        anchor = previous | {
            "registered": previous["valid"],
            "watches": previous["valid"],
        }
        with (
            patch.object(
                data,
                "_earlier",
                return_value=((previous | {"episodes": 0}, []), (anchor, [])),
            ),
            self.assertRaises(ValueError),
        ):
            data.load(2014)
        with (
            patch.object(
                data, "_earlier", return_value=((previous, []), (previous, []))
            ),
            self.assertRaises(ValueError),
        ):
            data.load(2014)

    def test_2015_must_match_the_anchor_only_cohort(self):
        ref = data.second.read()
        locked = ref["locked"]["primary"]["source"]
        anchor = ref["anchor_only"]["primary"]["source"]
        with (
            patch.object(
                data.second.run,
                "load",
                return_value=(
                    ref["coverage"],
                    (locked, []),
                    (anchor | {"returns": 0}, []),
                ),
            ),
            self.assertRaises(ValueError),
        ):
            data.load(2015)

    def test_malformed_output_rejected(self):
        for raw in (b"", b"0 0 x 0\n", b"0 0 0 0\n0 0\nalternative\n"):
            with self.assertRaises(ValueError):
                data._decode(raw)
