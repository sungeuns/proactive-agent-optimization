import base64
import io
import json
import re
import unittest
import zipfile

from optional import catch_renew_readycast as main
from optional import catch_renew_readycast_kit as kit
from optional import catch_renew_readycast_visual as visual
from tools import offerwatch_renew_readycast_audit as tool


class Timings(unittest.TestCase):
    def test_callbacks(self):
        measured = main.compute()
        self.assertEqual(measured, json.loads(main.OUT.read_bytes()))
        for arm, m in measured["main"].items():
            self.assertEqual(m["calls"], 32)
            self.assertEqual(m["calls"], m["passed"])
            t = m["sumUs"]
            self.assertEqual(
                t["arrivalToGate"],
                sum(t[k] for k in ("decode", "registration", "mcp", "ledger", "other")),
            )
            self.assertEqual(t["sourceToGate"], t["prepareFrame"] + t["arrivalToGate"])
            count = {"start": 80, "reader": 65, "ledger": 20, "both": 5}[arm]
            for run in m["runs"]:
                self.assertEqual(count, run["localStarts"])
        for ms, groups in measured["deadline"].items():
            self.assertEqual([groups[k]["calls"] for k in ("start", "both")], [24, 24])
            self.assertEqual(
                [groups[k]["passed"] for k in ("start", "both")],
                [24 if ms == "500" else 0, 24],
            )

    def test_refuse_out_of_order_or_removed_checks(self):
        for field in ("order", "missing", "repeated", "other", "late"):
            r = main.load("first")
            w = r["runs"][0]["rows"][1]
            rec = w["results"][0]
            if field == "order":
                rec["events"][1][1] = w["begin"]
            if field == "missing":
                rec["events"].pop()
            if field == "repeated":
                rec["repeat"] = "won"
            if field == "other":
                rec["id"] = 2
            if field == "late":
                r["races"][0]["rows"][1]["results"][0]["emitted"] = True
            with self.assertRaises((ValueError, AssertionError, RuntimeError)):
                main.inspect(r, "first")

    def test_screens(self):
        doc, csv = visual.compute()
        self.assertEqual(doc, json.loads(visual.OUT.read_bytes()))
        self.assertEqual(csv, visual.EXPORT.read_bytes())
        self.assertEqual(len(csv.splitlines()), 97)
        score = tool.summarize(csv)
        self.assertEqual(score["comparable"], 24)
        for arm, m in doc["groups"].items():
            self.assertEqual((m["units"], m["visible"], m["sent"]), (24, 24, 24))
            self.assertEqual(
                m["unknownFrames"] + m["extraSegments"] + m["firstWrong"], 0
            )
            self.assertEqual(m["timely"]["800"], score["methods"][arm]["hits"])
            self.assertEqual(m["timely"]["1100"], 24)

    def test_invalid_screen(self):
        for n in range(4):
            trace = visual.load("first")
            lane = trace["runs"][0]["screens"]["frames"][0]
            if n == 0:
                lane["events"].pop("2")
            elif n == 1:
                lane["frames"][0][0][0] = 0
            elif n == 2:
                lane["frames"][0][1][2] = "suspect"
            else:
                trace["templates"][0] = {}
            with self.assertRaises((ValueError, AssertionError, RuntimeError)):
                list(visual.inspect(trace, "first"))

    def test_deadline_from_pixels(self):
        trace = visual.load("first")["runs"][0]
        lane = trace["screens"]["frames"][0]
        row = trace["metrics"]["rows"][1]
        for line in lane["frames"]:
            original = line[0][2]
            if original == "exact":
                line[0][2] = "wrong"
            line[1][2] = "blank"
        data = list(visual.pixels(lane, row))
        self.assertEqual(data[0]["accurate"], 0)
        self.assertIsNone(data[1]["seenUs"])
        self.assertEqual(visual.summary(data)["timely"]["1500"], 2)

    def test_kit(self):
        blob = kit.bundle()
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            self.assertIsNone(z.testzip())
            page = z.read("실습.html")
            self.assertEqual(page, (kit.ROOT / kit.PAGE).read_bytes())
            self.assertEqual(z.read("lab.csv"), visual.EXPORT.read_bytes())
            self.assertEqual(
                z.read("paired.csv"),
                (kit.ROOT / "examples/renew-readycast/paired.csv").read_bytes(),
            )
            raw = re.search(rb'const kit =\s*"([^"]+)"', page).group(1)
            with zipfile.ZipFile(
                io.BytesIO(base64.b64decode(raw, validate=True))
            ) as small:
                self.assertEqual(
                    set(small.namelist()), set(z.namelist()) - {"실습.html"}
                )
                self.assertTrue(
                    all(small.read(k) == z.read(k) for k in small.namelist())
                )
        for candidate in (kit.KIT, kit.ROOT / kit.KIT.name):
            if candidate.exists():
                self.assertEqual(candidate.read_bytes(), blob)
