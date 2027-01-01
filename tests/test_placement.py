"""Offline replay of whole WooCommerce product pages and actual OpenClaw excerpts."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import placement as p


class Placement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.primary = json.loads(p.REPORT.read_bytes())
        cls.extra = json.loads(p.EXTRA.read_bytes())
        cls.suites = [
            p.unpack(record["capture"]) for record in (cls.primary, cls.extra)
        ]

    def observation(self, key, mode, limit, extra=False):
        i = p.labels(extra).index(key)
        rows = self.suites[extra]["capture"]["reads"]
        return next(
            r for r in rows if (r["i"], r["mode"], r["limit"]) == (i, mode, limit)
        )

    def test_offline_replay_and_denominators(self):
        with (
            patch.object(p, "render", side_effect=AssertionError),
            patch.object(p, "fetch", side_effect=AssertionError),
        ):
            p.verify(self.primary)
            p.verify(self.extra, True)
        self.assertEqual((self.primary["pages"], self.primary["fetches"]), (88, 352))
        self.assertEqual((self.extra["pages"], self.extra["fetches"]), (48, 192))
        for mode in ("text", "markdown"):
            for limit, hits, truncated, wrong in ((4096, 43, 44, 0), (32768, 63, 0, 4)):
                summary = self.primary["summary"][f"{mode}-{limit}"]
                score = sum((Counter(row) for row in summary.values()), Counter())
                self.assertEqual((score["pages"], score["eligible"]), (88, 68))
                self.assertEqual(
                    (score["correct"], score["truncated"], score["false"]),
                    (hits, truncated, wrong),
                )

    def test_seller_paragraph_order_and_strong_markup_control(self):
        for i, (layout, size, position) in enumerate(p.labels(False)):
            source = self.suites[0]["pages"][i]
            if position == "alone":
                self.assertEqual(p.full(source), "T")
                continue
            excerpt, desc = source.split('id="tab-description"', 1)
            self.assertEqual(
                "event-4" in excerpt, position in ("short", "repeat", "split")
            )
            self.assertEqual(
                'data-ow-field="validThrough"' in desc, position == "marked"
            )
            if position in ("front", "marked", "end"):
                self.assertEqual(
                    desc.index("event-4") < desc.index("1. "), position != "end"
                )
            if position in ("apart", "split", "conflict"):
                sequence = p.full(source)
                self.assertEqual(sequence, "TC")
                self.assertIsNone(p.select(sequence))
            if position == "nearby":
                self.assertEqual(p.full(source), "OT")
                self.assertEqual(p.select("OT"), "T")
            if position == "repeat":
                self.assertEqual(p.select(p.full(source)), "T")
            if position == "other":
                self.assertIsNone(p.select(p.full(source)))

    def test_position_and_length_are_different_failures(self):
        for layout in ("ko", "revised", "en", "ja"):
            for mode in ("text", "markdown"):
                for pos in ("short", "front", "marked", "end"):
                    narrow = self.observation((layout, "long", pos), mode, 4096)
                    wide = self.observation((layout, "long", pos), mode, 32768)
                    self.assertIs(narrow["truncated"], True)
                    self.assertIs(wide["truncated"], False)
                    self.assertEqual(
                        p.codes(narrow["text"].splitlines()),
                        "T" if pos in ("front", "marked") else "",
                    )
                    self.assertEqual(
                        p.codes(wide["text"].splitlines()),
                        "" if pos == "short" else "T",
                    )
                split = self.observation((layout, "long", "split"), mode, 32768)
                self.assertIs(split["truncated"], False)
                self.assertEqual(p.codes(split["text"].splitlines()), "C")
                apart = self.observation((layout, "long", "apart"), mode, 32768)
                self.assertEqual(p.codes(apart["text"].splitlines()), "TC")

    def test_short_description_loss_is_not_monotonic(self):
        for mode in ("text", "markdown"):
            for limit in (4096, 32768):
                before = self.observation(("ja", "medium", "short"), mode, limit)
                after = self.observation(("ja", "18", "short"), mode, limit, True)
                self.assertFalse(before["truncated"] or after["truncated"])
                self.assertEqual(p.codes(before["text"].splitlines()), "")
                self.assertEqual(p.codes(after["text"].splitlines()), "T")

    def test_raw_fallback_only_after_abstention_can_miss_an_accepted_conflict(self):
        for mode in ("text", "markdown"):
            small = self.primary["source_replay"][mode + "-4096"]
            wide = self.primary["source_replay"][mode + "-32768"]
            self.assertEqual(
                small["raw"], {"raw_checks": 88, "correct": 68, "false": 0}
            )
            self.assertEqual(
                small["truncated"], {"raw_checks": 44, "correct": 67, "false": 0}
            )
            self.assertEqual(
                small["abstention"], {"raw_checks": 45, "correct": 68, "false": 0}
            )
            self.assertEqual(
                wide["abstention"], {"raw_checks": 21, "correct": 68, "false": 4}
            )

    def test_linked_control_keeps_all_copy_in_two_documents(self):
        labels = p.labels(True)
        pages = self.suites[1]["pages"]
        for layout in ("ko", "revised", "en", "ja"):
            linked = pages[labels.index((layout, "long", "linked"))]
            guide_index = labels.index((layout, "long", "guide"))
            self.assertIn(f'href="/product/{guide_index}"', linked)
            guide = pages[guide_index]
            original = dict(p.panel())[layout, "long", "front"]["long"].splitlines()[1:]
            self.assertEqual(len(original), 75)
            self.assertTrue(all(para in linked for para in original[:3]))
            self.assertTrue(
                all(para in guide and para not in linked for para in original[3:])
            )
            for mode in ("text", "markdown"):
                folded = self.observation((layout, "long", "fold"), mode, 4096, True)
                short = self.observation((layout, "long", "linked"), mode, 4096, True)
                self.assertTrue(folded["truncated"])
                self.assertFalse(short["truncated"])
                self.assertEqual(p.codes(short["text"].splitlines()), "T")
                details = self.observation((layout, "long", "guide"), mode, 32768, True)
                self.assertEqual(details["count"], 1)
                self.assertFalse(details["truncated"])
                self.assertTrue(
                    all(
                        paragraph[3:-4] in details["text"] for paragraph in original[3:]
                    )
                )

    def test_reject_reordered_reads_mutated_source_and_trailing_data(self):
        for field, value in (("count", 2), ("mode", "markdown"), ("limit", 32768)):
            data = deepcopy(self.suites[0])
            data["capture"]["reads"][0][field] = value
            with self.assertRaises(ValueError):
                p.analyze(p.pack(data))
        data = deepcopy(self.suites[0])
        data["pages"][0] = data["pages"][-1]
        with self.assertRaises(ValueError):
            p.analyze(p.pack(data))
        with self.assertRaises(ValueError):
            p.unpack(p.pack(data) + "AAAA")
