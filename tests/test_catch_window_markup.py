"""Cross-check Chromium's local and absolute interval decoding."""

import copy
import json
import unittest

from optional import catch_window_markup as m


class WindowMarkup(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(m.FILE.read_bytes())
        self.rec = self.doc["records"][0]
        self.values = self.rec["results"]

    def test_all_zones(self):
        totals = m.verify(self.doc)
        self.assertEqual(len(self.doc["records"]), 8)
        for key in ("text", "time", "json"):
            self.assertEqual(
                totals[key], {"correct": 40, "wrong": 0, "hold": 0, "in_window": 40}
            )
        self.assertEqual(
            totals["local"], {"correct": 6, "wrong": 30, "hold": 4, "in_window": 6}
        )
        self.assertEqual(
            totals["zone"], {"correct": 20, "wrong": 0, "hold": 20, "in_window": 20}
        )

    def test_reverse_control(self):
        for forward, back in zip(
            self.doc["records"][:4], self.doc["records"][:3:-1], strict=True
        ):
            self.assertEqual(forward | {"rep": 1}, back)

    def test_same_screen_and_private_fields_absent(self):
        import re

        pages = m.pages()
        content = []
        for key in ("text", "time", "json"):
            clean = pages[key].split("<script")[0]
            content.append(re.sub("<[^>]+>", "", clean))
            self.assertNotIn("sale_price", pages[key])
            self.assertNotIn("cap", pages[key])
        self.assertEqual(len(set(content)), 1)
        self.assertNotIn("<time", pages["text"])
        self.assertEqual(pages["time"].count("<time "), 20)
        raw = (
            pages["json"]
            .partition('id="offerwatch-windows">')[-1]
            .partition("</script>")[0]
        )
        self.assertEqual(json.loads(raw), self.values["json"])
        self.assertTrue(
            all(set(r) == {"sku", "start_ms", "end_ms"} for r in self.values["json"])
        )

    def test_fractional_midnight(self):
        item = self.values["text"][0]
        self.assertEqual(item["start_ms"] % 1000, 875)
        self.assertEqual(item["end_ms"] - item["start_ms"], 10250)

    def test_crossing_dst_uses_offsets_at_both_ends(self):
        for i in (2, 9):
            row = self.values["time"][i]
            self.assertEqual(row["end_ms"] - row["start_ms"], 600000)
        self.assertIn("2026-11-01T01:55:00.000-04:00", m.document("time"))
        self.assertIn("2026-11-01T01:05:00.000-05:00", m.document("time"))
        self.assertIsNone(self.values["zone"][9])
        self.assertIsNone(self.values["local"][9])
        self.assertEqual(self.values["zone"][2], self.values["time"][2])

    def test_effect_on_batching(self):
        for rec in self.doc["records"]:
            for left, right, gap in ((3, 4, 3600000), (5, 6, 1800000)):
                parsed = rec["results"]
                a, b = parsed["local"][left], parsed["local"][right]
                self.assertEqual(
                    (a["start_ms"], a["end_ms"]), (b["start_ms"], b["end_ms"])
                )
                self.assertIsNone(parsed["zone"][left])
                self.assertIsNone(parsed["zone"][right])
                p, q = parsed["json"][left], parsed["json"][right]
                self.assertLess(p["end_ms"], q["start_ms"])
                self.assertEqual(q["start_ms"] - p["start_ms"], gap)

    def test_cross_representation_guard(self):
        guard = self.rec["guards"]
        self.assertEqual(guard["clean"], self.values["time"])
        self.assertEqual(
            {k for k, v in guard.items() if v is not None}, {"clean", "common"}
        )
        self.assertEqual(guard["common"][0]["end_ms"], guard["clean"][0]["end_ms"] + 1)
        self.assertEqual(guard["common"][1:], guard["clean"][1:])

    def test_reject_incomplete_evidence(self):
        for key in ("zone", "local", "json", "time", "text"):
            doc = copy.deepcopy(self.doc)
            del doc["records"][0]["results"][key]
            with self.assertRaises(ValueError):
                m.verify(doc)
        self.doc["records"].pop()
        with self.assertRaises(ValueError):
            m.verify(self.doc)

    def test_reject_changed_outputs(self):
        for path, val in (
            (("sources", str(m.PLAN.relative_to(m.ROOT))), "abc"),
            (("records", 0, "offsets", 1), -345),
            (("records", 4, "guards", "string"), {}),
            (("records", 6, "identical"), True),
            (("records", 7, "rep"), False),
            (("records", 3, "results", "json", 1, "end_ms"), "123"),
            (("records", 0, "results", "time", 0, "sku"), "WX-09"),
            (("bytes", "time"), 0),
        ):
            doc = copy.deepcopy(self.doc)
            target = doc
            for k in path[:-1]:
                target = target[k]
            target[path[-1]] = val
            with self.subTest(path=path), self.assertRaises(ValueError):
                m.verify(doc)

    def test_invalid_styles(self):
        with self.assertRaises(ValueError):
            m.document("html-injection")
        with self.assertRaises(ValueError):
            m.reference("time", "arbitrary")
