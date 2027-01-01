"""Cold replay of published descriptions, extracted offers and display blockers."""

import json
import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import unseen_agent as s


class PublishedDescriptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(s.REPORT.read_bytes())
        cls.rows = s.source()
        cls.responses = dict(
            zip(s.keys(cls.rows), cls.record["capture"]["fetched"], strict=True)
        )

    def test_uses_only_published_html_once_per_mode(self):
        with (
            patch.object(s.agent, "measure", side_effect=AssertionError),
            patch.object(s.store, "shop", side_effect=AssertionError),
        ):
            s.verify(self.record)
        self.assertEqual(len(self.rows), 28)
        self.assertEqual(len(self.responses), 336)
        for (slug, arm, phase, mode), request in zip(
            self.responses, s.inputs(self.rows), strict=True
        ):
            source = self.rows[slug][arm][phase]["html"]
            self.assertEqual(request["page"], source)
            self.assertEqual(request["mode"], mode)
            obs = self.responses[slug, arm, phase, mode]
            self.assertEqual(obs["hits"], 1)
            self.assertEqual(obs["extractor"], "raw-html")
            self.assertEqual(obs["text"], s.store.sentence(source))

    def test_real_markers_and_visible_control(self):
        for slug, phase, mode in product(self.rows, s.PHASES, s.MODES):
            published = self.rows[slug]["both"][phase]["html"]
            self.assertEqual(published.count("data-ow-field="), 6)
            self.assertNotIn("itemprop", published)
            plain = self.responses[slug, "plain", phase, mode]["text"]
            labeled = self.responses[slug, "both", phase, mode]["text"]
            cue = self.responses[slug, "cue", phase, mode]["text"]
            self.assertEqual(labeled, plain)
            self.assertNotIn("data-ow-field=", labeled)
            self.assertEqual(cue.count("#105000"), 1)

    def test_all_reader_controls_and_price_swap(self):
        for mode in s.MODES:
            metrics = self.record["summary"][mode]
            for method, (correct, unknown, misread) in {
                "plain": (0, 28, 0),
                "with_price": (19, 8, 1),
                "shape": (18, 10, 0),
                "marked": (28, 0, 0),
                "cue": (28, 0, 0),
                "cue_text_only": (0, 28, 0),
            }.items():
                start = metrics["start"][method]
                updated = metrics["cut"][method]
                self.assertEqual(
                    start["correct_candidate"] + start["wrong_candidate"], 0
                )
                self.assertEqual(updated["exact"], correct)
                self.assertEqual(updated["correct_candidate"], correct)
                self.assertEqual(updated["unknown"], unknown)
                self.assertEqual(updated["misread"], misread)
                self.assertEqual(updated["wrong_candidate"], 0)
                self.assertEqual(updated["guest_sale_match"], 0)
            raw = self.rows["extra-11"]["plain"]["start"]["html"]
            current = self.responses["extra-11", "plain", "cut", mode]["text"]
            wrong = s.decode("with_price", raw, None, current)
            self.assertEqual((wrong["identifier"], wrong["price"]), ("95000", "105000"))
            self.assertFalse(s.candidate(wrong))

    def test_later_results_require_initial_markup(self):
        for slug, mode, method in product(self.rows, s.MODES, ("cue", "marked")):
            arm = s.METHODS[method]
            raw = self.rows[slug][arm]["start"]["html"]
            first, current = (
                self.responses[slug, arm, p, mode]["text"] for p in s.PHASES
            )
            self.assertEqual(
                s.decode(method, raw, first, current), s.r.values("tie", "cut")
            )
            with self.assertRaises(ValueError):
                s.decode(method, first, first, current)

    def test_candidate_boundary_and_live_price_counterexample(self):
        target = s.r.values("tie", "cut")
        edge = dict(target, validThrough="2027-03-02T11:01:00Z", price="100000")
        self.assertTrue(s.candidate(edge))
        for changes in (
            {"price": "100001"},
            {"sku": "LT-84"},
            {"identifier": "95000"},
            {"validThrough": "2027-03-02T11:00:59Z"},
            {"priceCurrency": "USD"},
            {"validFrom": "2027-03-02T11:00:01Z"},
        ):
            self.assertFalse(s.candidate(edge | changes))
        self.assertEqual(self.record["regular_price_observed"], 168)
        self.assertEqual(self.record["sent"], 0)
        for row in self.rows.values():
            for arm in row.values():
                self.assertFalse(s.sale_matches(target, arm["cut"]))
        self.assertTrue(s.sale_matches(target, {"on_sale": True, "price": "95000"}))
        self.assertFalse(s.sale_matches(target, {"on_sale": True, "price": "100001"}))
        self.assertFalse(s.sale_matches(target, {"on_sale": False, "price": "95000"}))

    def test_incomplete_reordered_and_mismatched_evidence(self):
        for change in ("reordered", "missing", "text", "price", "summary"):
            bad = deepcopy(self.record)
            rows = bad["capture"]["fetched"]
            if change == "reordered":
                rows[0], rows[1] = rows[1], rows[0]
            elif change == "missing":
                rows.pop()
            elif change == "text":
                rows[0]["text"] += "!"
            elif change == "price":
                bad["clock"]["max_krw"] = 150000
            else:
                bad["summary"]["text"]["cut"]["cue"]["exact"] = 27
            with self.subTest(change=change), self.assertRaises(ValueError):
                s.verify(bad)
