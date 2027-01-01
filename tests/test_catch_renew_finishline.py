"""Tamper, scope, timing, and route coverage of the two new isolated trials."""

import io
import json
import unittest
import zipfile

from optional import catch_renew_finishline as f
from optional import catch_renew_finishline_kit as kit


class Timing(unittest.TestCase):
    def test_interactive(self):
        evidence = kit.evidence()
        self.assertEqual(len(evidence["cases"]), 12)
        raw = kit.bundle(evidence)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertNotIn(b"href=", z.read("실습.html"))
            self.assertIn("try.cjs", z.namelist())
            self.assertEqual(
                z.read("offerwatch_renew_finishline.js"),
                (f.ROOT / "tools/offerwatch_renew_finishline.js").read_bytes(),
            )
        self.assertEqual(kit.WEB.read_bytes(), kit.screen(evidence, raw))

    def test_streak_break(self):
        self.assertEqual(f.longest([list(range(0, 1100, 100))], 1000), 900)
        self.assertEqual(f.longest([list(range(0, 1100, 100))], 1001), 1000)
        self.assertEqual(f.longest([[0, 100, 201, 299, 398]], 500), 197)
        self.assertEqual(f.longest([[10, 80], [90, 150]], 300), 70)
        with self.assertRaises(ValueError):
            f.longest([[20, 10]], 500)

    def test_archive(self):
        t = f.totals(f.archived())
        for method in f.METHODS:
            self.assertEqual(t[method]["eligible"], 44)
            self.assertEqual(t[method]["wrong"], 0)
            self.assertEqual(t[method]["late_removal"], 0)
        for fmt in ("html", "json"):
            self.assertEqual(t["current-" + fmt]["correct"], 12)
            self.assertEqual(t["history-" + fmt]["correct"], 44)
        self.assertEqual(t["history-json"]["by_1600"], 38)
        self.assertEqual(t["wait-json"]["by_1600"], 18)
        self.assertEqual(t["serial-json"]["correct"], 37)
        self.assertEqual(t["serial-json"]["brief"], 1)

    def test_attacks(self):
        for key in ("wrong_bill", "late", "duplicate", "missing", "region", "digest"):
            with self.subTest(key=key):
                doc = json.loads(f.PATH.read_bytes())
                w = doc["runs"][0]["worlds"]["plain"]
                record = w["groups"]["04524"][0]
                page = record["page"]
                if key == "wrong_bill":
                    record["live"]["OW-E"][1]["total"] += 1
                if key == "late":
                    page["draw"]["OW-E"] = page["start"] + 1000
                if key == "missing":
                    w["groups"].pop("63122")
                if key == "duplicate":
                    next(iter(page["visible"].values())).append([890, 900])
                if key == "region":
                    w["frames"][1]["public"]["rates"]["63122"] -= 1
                if key == "digest":
                    record["sha"] = "unchanged"
                with self.assertRaises((ValueError, AssertionError)):
                    f.validate(doc)

    def test_bundle_mismatch(self):
        doc = json.loads(f.RACE.read_bytes())
        r = doc["runs"][0]["worlds"]["plain"]["groups"]["04524"][2]
        self.assertEqual(r["method"], "public")
        r["batches"][0]["data"]["rows"][1]["cleared"] = False
        with self.assertRaises(ValueError):
            f.validate(doc, True)
        r["batches"][0]["data"]["rows"][1]["cleared"] = True
        r["batches"][0]["data"]["rows"][0]["costs"][-1] += 1
        with self.assertRaises((ValueError, AssertionError)):
            f.validate(doc, True)

    def test_race(self):
        t = f.totals(f.archived(True))
        self.assertEqual(set(t), set(f.FAST))
        for m in f.FAST:
            self.assertEqual(t[m]["eligible"], 44)
            self.assertEqual(t[m]["wrong"], 0)
        self.assertEqual(t["targeted"]["items"], 52)
        self.assertEqual(t["public"]["items"], 96)
        self.assertEqual(t["loop"]["items"], 96)
        self.assertEqual([t[k]["correct"] for k in f.FAST], [16, 36, 44, 44])
        self.assertEqual([t[k]["brief"] for k in f.FAST], [2, 8, 0, 0])
