"""Rebuild every controlled MIME variant and check the observed adapter outputs."""

import json
import unittest

from optional import digest_panel as panel
from optional import digest_reader as d
from optional import digest_reader_follow as f
from optional import inbox_reader as lab
from tools import digest


class DigestReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(d.RESULT.read_bytes())
        cls.follow = json.loads(f.RESULT.read_bytes())
        cls.base = [r for r in cls.data["decoded"] if r["cte"] == d.CTES[0]]
        cls.trials = {r["name"]: r for r in cls.base if r["name"] in d.TRIALS}
        cls.extra = [r for r in cls.follow["decoded"] if r["cte"] == d.CTES[0]]

    def test_full_replay(self):
        for module, data, size in [(d, self.data, 156), (f, self.follow, 288)]:
            self.assertEqual(d.lab.canonical(module.run()), module.RESULT.read_bytes())
            self.assertEqual((len(data["encoded"]), len(data["decoded"])), (size, size))
            self.assertEqual(data["limit"], 20000)
            self.assertEqual(data["openclaw"], "2026.12.12")

    def test_boundary_and_overflow(self):
        for mode, cap in self.data["boundaries"].items():
            row = next(r for r in self.base if r["name"] == mode and r["size"] == cap)
            self.assertEqual(
                (row["intact"], row["ordered"], row["cut"]), (cap, True, False)
            )
            self.assertLessEqual(row["bytes"], lab.CAP)
            if cap < 999:
                other = next(
                    r for r in self.base if r["name"] == mode and r["size"] == cap + 1
                )
                self.assertGreater(other["bytes"], lab.CAP)
                self.assertFalse(other["ordered"])
                self.assertTrue(other["cut"])
                self.assertEqual(other["positions"], [True, True, False])
        self.assertEqual(self.data["boundaries"]["ship_tag"], 88)
        self.assertEqual(self.data["boundaries"]["ship_common"], 600)
        self.assertEqual(self.data["boundaries"]["sale_table"], 540)

    def test_matching_and_omissions(self):
        hd, rows = d.lines("sale_shared", 48)
        self.assertEqual(d.matched("sale_shared", 48, "\n".join(rows))["intact"], 0)
        self.assertEqual(
            d.matched("sale_shared", 48, "\n".join(hd + rows + [rows[0]]))["intact"], 47
        )
        perm = d.matched("sale_shared", 48, "\n".join(hd + rows[::-1]))
        self.assertEqual(perm["intact"], 48)
        self.assertFalse(perm["ordered"])
        self.assertTrue(self.trials["reversed"]["all_rows"])
        for name in ("dup_cut", "dup_price", "html_stale", "ld_conflict"):
            self.assertTrue(self.trials[name]["first"])
            self.assertFalse(self.trials[name]["expected_candidate"])
        self.assertTrue(self.trials["html_stale"]["all_rows"])
        self.assertFalse(self.trials["dup_price"]["all_rows"])
        self.assertEqual(
            [self.trials[x]["count"] for x in ("dup_price", "dup_cut")], [2, 1]
        )
        self.assertFalse(self.trials["blank_summary"]["first"])

    def test_limit_and_utf8(self):
        self.assertEqual(self.trials["exact_cap"]["bytes"], 20000)
        self.assertFalse(self.trials["exact_cap"]["cut"])
        self.assertEqual(self.trials["over_cap"]["bytes"], 20001)
        self.assertTrue(self.trials["over_cap"]["cut"])
        for name in ("utf8_front", "utf8_back"):
            self.assertEqual(self.trials[name]["mapped_body_bytes"], 19998)
            self.assertFalse(self.trials[name]["replacement"])

    def test_same_decoded_size_and_different_order(self):
        layouts = {
            r["mode"]: r
            for r in self.extra
            if r["group"] == "layout" and r["id"] == 384
        }
        self.assertEqual({layouts[m]["bytes"] for m in f.ORDER}, {122880})
        self.assertEqual([layouts[m]["either"] for m in f.ORDER], [63, 327, 77])
        self.assertEqual([layouts[m]["both"] for m in f.ORDER], [62, 0, 0])
        self.assertEqual(layouts["varied"]["either"], 384)
        self.assertEqual(layouts["shared"]["either"], 384)
        self.assertLess(layouts["shared"]["bytes"], layouts["table"]["bytes"])

    def test_decoding_short_summaries(self):
        for data, total in ((self.data, 1), (self.follow, 7)):
            mismatch = [
                a
                for a, b in zip(data["decoded"], data["encoded"], strict=True)
                if a != b
            ]
            self.assertEqual(len(mismatch), total)
            self.assertTrue(
                all(r["cte"] == "base64" and r["replacement"] for r in mismatch)
            )
            self.assertFalse(any(r.get("replacement", False) for r in data["encoded"]))

    def test_cross_check_seller_tool(self):
        for template, expected in zip(digest.FORMATS, [14, 3, 14, 16, 16], strict=True):
            runs = [
                r
                for r in self.extra
                if r["group"] == "exercise" and r["mode"] == template
            ]
            self.assertEqual(sum(r["found"] for r in runs[: len(panel.BASE)]), expected)
            self.assertTrue(
                all(r["visible"] == 48 and r["found"] for r in runs[len(panel.BASE) :])
            )
