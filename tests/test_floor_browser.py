"""Regrade both real Chromium runs, including missed and denied alerts."""

import io
import json
import unittest
import zipfile

from optional import floor_evidence as lab
from optional import floor_page as page
from tools import floor_kit as kit


class FloorBrowser(unittest.TestCase):
    def test_permission_limited_archive_and_standalone_html(self):
        raw = kit.package()
        self.assertEqual(raw, kit.package())
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(set(z.namelist()), set(kit.FILES))
            for name in z.namelist():
                self.assertEqual(
                    z.read(name), (kit.ROOT / kit.PREFIX / name).read_bytes()
                )
            permissions = json.loads(z.read("manifest.json"))["permissions"]
            self.assertEqual(
                sorted(permissions), ["alarms", "notifications", "storage"]
            )
        self.assertEqual(page.evidence(), json.loads(page.SAMPLE.read_bytes()))
        self.assertEqual(page.page(), page.PAGE.read_text())

    def test_real_public_pair(self):
        for label, first, last in lab.p.CASES:
            for i, free in enumerate((first, last)):
                make = lab.p.document
                text = make(label, i, "html", 5000, 90000 if free else 105000)
                twin = make(label, i, "typed", 5000, 90000 if free else 105000)
                self.assertEqual(text["head"], twin["head"])
                self.assertEqual(text["doc"], twin["doc"].split("<script")[0])
                self.assertNotIn("<script", text["doc"])
                self.assertEqual(twin["doc"].count("<script"), 1)

    def test_first_success_and_revocation(self):
        for rows in lab.read():
            stats = lab.stats(rows)
            self.assertEqual(len(rows), 14)
            self.assertEqual([x["eligible"] for x in stats.values()], [12] * 8)
            self.assertEqual(sum(x["private"] for x in stats.values()), 99)
            self.assertEqual(
                [stats[k]["private"] for k in lab.p.MODES],
                [13, 13, 9, 9, 9, 11, 13, 22],
            )
            for case in rows:
                v = case["by"]
                if case["label"] == "stop":
                    self.assertTrue(
                        all(x["public"] == x["private"] == 0 for x in v.values())
                    )
                if case["label"] == "away":
                    self.assertTrue(
                        all(
                            x["phases"][0]["step"] == "expired" and not x["confirmed"]
                            for x in v.values()
                        )
                    )
                if case["label"] == "restart":
                    self.assertTrue(all(x["phases"][0]["cold"] for x in v.values()))
                if case["label"] == "new_wrong":
                    self.assertEqual(v["guard"]["phases"][1]["step"], "skip")
                    self.assertEqual(v["audit"]["phases"][1]["step"], "sent")

    def test_changes_cannot_silently_improve_outcomes(self):
        for kind in ("extra", "deadline", "damaged", "lost"):
            raw = json.loads(lab.p.RESULT.read_bytes())
            if kind == "extra":
                raw["rows"][10]["requests"].extend(raw["rows"][0]["requests"])
            elif kind == "deadline":
                raw["rows"][0]["views"]["typed"]["watch"]["clear"] = lab.p.SPAN
            elif kind == "damaged":
                raw["rows"][1]["requests"][0]["length"] = 1
            else:
                raw["rows"][2]["phases"][0]["due"] = 105000
            with self.assertRaises(RuntimeError):
                lab.audit(raw)

    def test_unreadable_is_never_a_hit(self):
        raw = json.loads(lab.p.RESULT.read_bytes())
        trace = raw["rows"][0]["phases"][0]["frames"]["typed"]
        self.assertEqual(lab.screen(trace, True)["outcome"], "hit")
        next(x for x in trace if x[2] == "exact")[2] = "other"
        self.assertTrue(lab.screen(trace, True)["flags"])
        scored = lab.audit(raw)[0]["by"]["typed"]
        self.assertTrue(scored["unknown"])
        self.assertFalse(scored["confirmed"])
