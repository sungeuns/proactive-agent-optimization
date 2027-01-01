"""Exact local exercise, measured workloads, and earlier discriminating conditions."""

import io
import random
import unittest
import zipfile

from optional import lantern_latch_pulse_gap_window_exchange as x
from optional import lantern_latch_pulse_gap_window_exchange_kit as kit
from optional import lantern_latch_pulse_gap_window_exchange_pack as pack
from optional import lantern_latch_pulse_gap_window_exchange_panel as panel


class Exchange(unittest.TestCase):
    def test_kit_is_seven_reproducible_sources(self):
        raw = kit.build()
        kit.verify(raw)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(
                archive.namelist(), sorted(kit.NAME + "/" + s for s in kit.SOURCES)
            )
            for name in kit.SOURCES:
                self.assertEqual(
                    archive.read(kit.NAME + "/" + name), (x.EXAMPLE / name).read_bytes()
                )

    def test_totals_and_timing(self):
        d = x.read()
        self.assertEqual(
            d["fixed"], {"empty": 4, "expired": 3, "pending": 6, "reject": 27}
        )
        self.assertEqual(d["random"]["caps"], 161415)
        self.assertEqual(
            d["random"]["decisions"], {"empty": 3501, "expired": 643, "pending": 856}
        )
        self.assertTrue(d["stress"]["bounce"][-2]["online"])
        self.assertFalse(d["stress"]["bounce"][-2]["current_only"])
        q = pack.read()
        packed = q["cases"]["stairs-149999"]
        self.assertGreater(packed["original"], packed["stored"] * 100)
        self.assertEqual(q["random"]["packets"], 1000)

    def test_sparse_panels_and_rejected_counts(self):
        data = panel.read()
        counts = panel.totals(data)
        self.assertEqual([counts[k]["packets"] for k in panel.MODES], [6414, 22400])
        self.assertEqual(sum(counts[k]["pending"] for k in panel.MODES), 234)
        self.assertEqual(sum(counts[k]["gzip_larger"] for k in panel.MODES), 323)
        data["years"]["2025"]["4"]["change"]["agent_equal"] += 1
        with self.assertRaises(ValueError):
            panel.check(data)

    def test_entry_forgets_before_window_and_keeps_precise_millisecond(self):
        when = x.E + x.H + 25
        for shift in (-1, 0, 1):
            t = x.E + 25 + shift
            path = [(x.E, 110), (t, 95), (when, 99)]
            self.assertEqual(x.entry(path, 100, when), t if shift > 0 else None)
        self.assertIsNone(x.entry([(x.E, 90), (when, 85)], 100, when))
        self.assertIsNone(x.entry([(x.E, 110), (when - 1, 90), (when, 111)], 100, when))

    def test_uneven_groups_and_stable_catalog(self):
        call = x.group_case(110, random.Random(31))
        self.assertEqual(len(call["catalog"]), 11)
        groups = [x.paths(dict(call, scope=i)) for i in (0, 1)]
        self.assertEqual(list(map(len, groups)), [6, 5])
        self.assertFalse(set(groups[0]) & set(groups[1]))
        self.assertEqual(
            list(groups[0]) + list(groups[1]), [r[0] for r in call["catalog"]]
        )
