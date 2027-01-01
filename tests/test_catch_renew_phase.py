"""Independent replay, tamper checks, exposure accounting, and offline smoke tests."""

import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_phase as study
from optional import catch_renew_phase_kit as kit


class PhaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.all = kit.payload()
        cls.raw = json.dumps(study.source("time"))

    def reject(self, mutate):
        doc = json.loads(self.raw)
        e = doc["data"]["events"][0]
        mutate(e["reports"][1], e["work"][1], e["frames"][1], e)
        with self.assertRaises(ValueError):
            study.audit(doc)

    def test_lane_timing(self):
        self.reject(lambda h, w, f, e: h.update(delay=840))
        self.reject(lambda h, w, f, e: h["steps"][0]["ticket"].update(asked=h["at"]))
        self.reject(
            lambda h, w, f, e: h["steps"][1]["ticket"].update(
                asked=h["steps"][0]["ticket"]["asked"] + 1999
            )
        )
        self.reject(
            lambda h, w, f, e: h["steps"][0].update(
                submit=h["steps"][0]["received"] - 1
            )
        )
        self.reject(lambda h, w, f, e: e.update(sent=e["slate"]["base"] * 1000 + 12))

    def test_cart_binding(self):
        self.reject(lambda h, w, f, e: w[0]["quote"]["bill"].update(total=99001))
        self.reject(lambda h, w, f, e: w[0]["ask"].update(sku="OW-C"))
        self.reject(lambda h, w, f, e: w[0].update(revoked=123))
        self.reject(lambda h, w, f, e: h["steps"][1].update(status="late"))
        self.reject(lambda h, w, f, e: h.update(listing="forged"))

    def test_display(self):
        self.reject(lambda h, w, f, e: f[0].__setitem__(1, "OW-A"))
        self.reject(lambda h, w, f, e: f[1].__setitem__(1, "OW-B+"))
        self.reject(lambda h, w, f, e: f[1].__setitem__(0, 0))
        self.reject(lambda h, w, f, e: h["steps"][0].update(ttl=1700))

        def extend(h, w, f, e):
            submitted = h["steps"][0]["submit"] - e["slate"]["base"] * 1000
            for sample in f:
                if submitted + 1100 <= sample[0] <= submitted + 1600:
                    sample[1] = "OW-A"

        self.reject(extend)

    def test_separate_populations(self):
        self.assertEqual(sum(len(v["groups"]) * 3 for v in self.all.values()), 792)
        for mode, r in self.all.items():
            for a in r["result"]["arms"]:
                q = a["primary"]
                self.assertEqual(q["eligible"], 36)
                self.assertEqual(q["shown"] + q["unknown"] + q["miss"], 36)
                self.assertEqual(q["checks"], 36)
                self.assertEqual(q["staleFrames"], 0)
                self.assertLessEqual(q["shown"], q["visible"])
                if mode in study.TERMS:
                    s = a["safety"]
                    self.assertEqual(s["eligible"], 9)
                    self.assertEqual(s["checks"], 7)
                    self.assertEqual(
                        s["outcomes"], {"sent": 4, "reject": 2, "off": 1, "none": 2}
                    )
                    self.assertEqual(s["staleFrames"], 0)
                else:
                    self.assertEqual(a["safety"]["eligible"], 0)

    def test_swap_and_missing(self):
        for i in (0, 2):
            for name in ("overlap", "swap"):
                a, b = self.all[name]["result"]["arms"][i : i + 2]
                self.assertFalse(a["early"])
                self.assertTrue(b["early"])
                self.assertEqual(a["primary"]["miss"], 18)
                self.assertEqual(b["primary"]["visible"], 36)
            combined = [
                self.all[key]["result"]["arms"][i + 1]["primary"]
                for key in ("overlap", "swap")
            ]
            self.assertEqual(sum(g["shown"] for g in combined), 69)
            self.assertEqual(sum(g["unknown"] for g in combined), 3)

    def test_kit(self):
        raw = kit.bundle(self.all)
        self.assertEqual(kit.page(self.all, raw), kit.PAGE.read_bytes())
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(raw)) as z,
        ):
            self.assertIsNone(z.testzip())
            base = Path(tmp) / "실습 파일"
            z.extractall(base)
            self.assertEqual(
                json.loads((base / "measured.json").read_bytes()), self.all
            )
            self.assertIn(
                b"20000", subprocess.check_output(["node", "check.cjs"], cwd=base)
            )
            command = ["node", "offerwatch_renew_phase.cjs"]
            report = json.loads(
                subprocess.check_output([*command, "timing.csv", "100"], cwd=base)
            )
            self.assertEqual(
                [report[k]["possible"] for k in ("fixed", "early")], [9, 18]
            )
            for arg in (
                ["missing-private.csv", "100"],
                ["timing.csv", "-1"],
                ["timing.csv", "2000"],
                ["measured.json", "1"],
                [],
            ):
                result = subprocess.run(
                    [*command, *arg], cwd=base, capture_output=True, check=False
                )
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)
                self.assertNotIn(b"private", result.stderr)
