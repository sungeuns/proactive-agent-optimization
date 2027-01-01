"""Reconcile actual offline tool output with four clean and four damaged page types."""

import hashlib
import json
import unittest
from collections import Counter, defaultdict

from optional.woo.fetch_zones import REPORT, SOURCE, consistent, count, pages
from tools import zone_brief, zone_offer
from tools.woo_watch import Invalid


class FetchZones(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(REPORT.read_bytes())
        cls.samples = cls.saved["samples"]
        cls.rows = json.loads(SOURCE.read_bytes())["observations"]
        cls.cases = list(pages())

    def test_installed_reader_and_replay_accounting(self):
        self.assertEqual(self.saved["openclaw"], "2026.12.12")
        self.assertEqual(self.saved["max_chars"], 4096)
        self.assertEqual(self.saved["scores"], count(self.samples))
        self.assertEqual(len(self.samples), 496)
        groups = Counter()
        hashes = defaultdict(set)
        for (_, _, name, body), sample in zip(self.cases, self.samples, strict=True):
            self.assertEqual(
                sample["sha256"], hashlib.sha256(body.encode()).hexdigest()
            )
            hashes[name].add(sample["sha256"])
            self.assertEqual(set(sample["results"]), {"text", "markdown"})
            for result in sample["results"].values():
                groups[name] += result["requests"]
                self.assertEqual(result["requests"], 1)
                self.assertIs(result["truncated"], False)
                self.assertEqual(
                    result["extractor"],
                    "raw" if name == "plain_text" else "readability",
                )
                self.assertLessEqual(result["length"], 4096)
                self.assertLess(len(result["text"]), result["length"])
        for name in ("ordinary", "embedded", "visible", "plain_text"):
            self.assertEqual(groups[name], 240)
            self.assertEqual(len(hashes[name]), 24 if name == "plain_text" else 96)
        for name in ("duplicate", "conflict", "missing", "stale"):
            self.assertEqual(groups[name], 8)
        self.assertEqual(sum(groups.values()), 992)

    def test_visible_sentences_survive_both_extractors(self):
        observed = {}
        for (index, style, name, body), sample in zip(
            self.cases[:480], self.samples[:480], strict=True
        ):
            data = self.rows[index]["public"]
            if name == "embedded":
                self.assertEqual(zone_offer.block(body), data)
            for mode, result in sample["results"].items():
                question = (index, style, mode)
                text = result["text"]
                brief = zone_brief.lines(data)
                if name == "plain_text":
                    self.assertEqual(text.split("\n"), brief)
                    self.assertEqual(zone_brief.extract(text), data["zones"])
                    continue
                heading = f"UTC · KRW {data['price']:,}"
                if mode == "markdown":
                    heading = "## " + heading
                expected = [
                    heading,
                    "재고 있음" if style.startswith("ko") else "In stock",
                ]
                if name == "visible":
                    expected.extend(brief[1:])
                    self.assertEqual(zone_brief.extract(text), data["zones"])
                    self.assertEqual(consistent(text, style), data["zones"])
                else:
                    with self.assertRaises(Invalid):
                        zone_brief.extract(text)
                expected.extend(
                    zone_offer.sentence(c, data["zones"][c], style)
                    for c in ("KR", "JP")
                )
                self.assertEqual([line for line in text.splitlines() if line], expected)
                if name == "ordinary":
                    observed[question] = text
                elif name == "embedded":
                    self.assertEqual(text, observed[question])
                    self.assertNotIn("before_coupon", text)
                    with self.assertRaises(Invalid):
                        zone_offer.block(text)
        self.assertEqual(len(observed), 240)

    def test_damaged_summary_needs_an_independent_comparison(self):
        for (index, style, name, _), sample in zip(
            self.cases[480:], self.samples[480:], strict=True
        ):
            actual = self.rows[index]["public"]["zones"]
            for result in sample["results"].values():
                text = result["text"]
                self.assertIsNone(consistent(text, style))
                self.assertIn(zone_offer.sentence("KR", actual["KR"], style), text)
                self.assertIn(zone_offer.sentence("JP", actual["JP"], style), text)
                if name == "stale":
                    brief = zone_brief.extract(text)
                    self.assertNotEqual(brief["KR"], actual["KR"])
                    self.assertEqual(brief["JP"], actual["JP"])
                else:
                    with self.assertRaises(Invalid):
                        zone_brief.extract(text)
