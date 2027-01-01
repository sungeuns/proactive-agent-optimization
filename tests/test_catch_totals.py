"""Synthetic raw TSV witnesses for the anonymous price panel extension."""

import json
import shutil
import subprocess
import unittest
from tempfile import TemporaryDirectory

from optional import catch_totals as totals


def fixture(year):
    base = ({2014: 16377, 2015: 16664}[year] * 24 - 1) * 3600
    lines = []

    def row(
        hour, price, fee="1.00", flag="yes", offset=0, item="item-a", seller="shop-x"
    ):
        epoch = base + (hour + 673 if hour is not None else 0) * 3600 + offset
        fields = [
            item,
            str(epoch),
            seller,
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
            "no",
        ]
        if year == 2015:
            fields.extend(["extra", "extra"])
        lines.append("\t".join(fields))

    row(None, "9.01")
    row(0, "9.00")
    row(1, "7.01", offset=20)  # Later observation in this hour appears first.
    row(1, "8.50")
    row(2, "8.49")
    row(2, "8.49")
    row(3, "8.49", fee="0.95")
    row(4, "8.49", flag="no")
    row(5, "8.49")
    row(5, "7.00")
    row(167, "8.1")
    row(None, "1.50", item="item-b")
    row(None, "0.01", fee="0", item="item-c", seller="shop-y")
    row(0, "0.01", fee="0", item="item-c", seller="shop-y")
    row(0, "123", item="item-d", seller="shop-z")  # No anchor.
    return ("\n".join(lines) + "\n").encode("ascii")


class Totals(unittest.TestCase):
    def test_frozen_sources_and_invalid_periods(self):
        info = totals.sources()
        self.assertEqual(info, json.loads(json.dumps(info)))
        self.assertEqual(info["parent"], totals.previous.PIN)
        self.assertNotEqual(info["units"]["2014"], info["units"]["2015"])
        for year in (2016, "2014", 2014.0, True):
            with self.assertRaises(ValueError):
                totals.load(year)

    def test_labels_must_agree_with_cents_in_every_slot(self):
        token = "HL" + "-" * 166 + ":100,96,95" + ",0" * 166
        self.assertEqual(totals._row(token)[1], (95, [96, 95] + [0] * 166))
        for change in (
            token.replace("HL", "LL"),
            token.replace("96", "95"),
            token.replace("100", "0"),
            token.replace("95", "-1"),
            token[:-2],
            token + ",0",
            token[:-1] + "1",
        ):
            with self.assertRaises(ValueError):
                totals._row(change)

    @unittest.skipUnless(shutil.which("g++"), "TSV replay requires g++")
    def test_both_raw_periods_preserve_anonymous_groups_and_mask(self):
        for year in (2014, 2015):
            with self.subTest(year=year), TemporaryDirectory() as folder:
                exe = totals._compile(year, folder)
                raw = subprocess.check_output([exe], input=fixture(year))
                self.assertNotIn(b"shop-", raw)
                self.assertNotIn(b"item-", raw)
                locked, meta, shops = totals._decode(raw)
                self.assertEqual(locked["watches"], 0)
                self.assertEqual(meta["watches"], 3)
                self.assertEqual(meta["sellers"], 2)
                self.assertEqual(meta["missing"], 3 * 168 - 5)
                self.assertEqual(meta["fee_mismatch"], 1)
                self.assertEqual(meta["episodes"], 1)
                self.assertEqual(
                    shops,
                    [
                        [(950, [1000, 950, 949] + [0] * 164 + [910]), (237, [0] * 168)],
                        [(0, [1] + [0] * 167)],
                    ],
                )
