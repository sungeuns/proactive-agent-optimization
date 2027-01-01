"""Audit the merchant evidence, history limits, actual desktop and installable kit."""

import io
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path

from optional import lantern_peak_kit as kit
from optional import lantern_peak_trial as trial
from tools import lantern_peak as agent
from tools import lantern_peak_demo as demo
from tools import lantern_peak_release as plugin

IDENTITY = ["demo", "ShopTrial", 10, "LOC01"]


class Local(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "trial.sqlite"
        self.files = kit.samples()
        self.shop = "demo"
        agent.start(self.db, IDENTITY, 100000, "peaks")

    def card(self, name):
        return self.files["sample/peaks/" + name + ".html"]

    def observe(self, seq, name):
        return agent.observe(self.db, self.shop, seq, self.card(name))

    def claim(self, seq, data):
        return agent.confirm(self.db, self.shop, seq, data)

    def test_early_late_reuse(self):
        self.assertFalse(self.observe(1, "start")["check"])
        self.assertEqual(self.observe(2, "first")["status"], "entered")
        self.assertEqual(self.observe(3, "same")["status"], "retry")
        with self.assertRaises(ValueError):
            self.claim(2, json.loads(self.files["sample/first.json"]))
        proof = json.loads(self.files["sample/first.json"]) | {"seq": 3}
        self.assertEqual(self.claim(3, proof)["matched_krw"], 100000)
        with self.assertRaises(ValueError):
            self.claim(3, proof)
        self.assertEqual(self.observe(4, "return")["status"], "returned")
        self.assertEqual(
            self.claim(4, json.loads(self.files["sample/return.json"]))["matched_krw"],
            98000,
        )
        self.assertFalse(self.observe(5, "return")["check"])

    def test_rollback_and_withdraw(self):
        self.observe(1, "start")
        self.observe(2, "first")
        for shop, seq, raw in [
            ("demo", 3, self.card("start")),
            ("demo", 2, self.card("same")),
            ("other", 3, self.card("same")),
            ("demo", 3, self.files["sample/two/return.html"]),
        ]:
            with self.assertRaises(ValueError):
                agent.observe(self.db, shop, seq, raw)
        agent.stop(self.db, self.shop)
        with self.assertRaises(ValueError):
            self.claim(2, json.loads(self.files["sample/first.json"]))
        with self.assertRaises(ValueError):
            self.observe(3, "return")
        with self.assertRaises(FileExistsError):
            agent.start(self.db, IDENTITY, 100000, "peaks")

    def test_control(self):
        self.observe(1, "start")
        self.observe(2, "first")
        proof = json.loads(self.files["sample/first.json"])
        for patch in [{"shop": "other"}, {"seq": True}, {"seq": 3}]:
            with self.assertRaises(ValueError):
                self.claim(2, proof | patch)
        for patch in [
            {"id": 11},
            {"sku": "LOC02"},
            {"quantity": True},
            {"address_matches": False},
            {"packages": []},
            {"errors": ["invalid"]},
            {"unit": "95001"},
        ]:
            with self.assertRaises(ValueError):
                self.claim(2, proof | {"cart": proof["cart"] | patch})

        def take(_):
            try:
                return self.claim(2, proof)["matched_krw"]
            except ValueError:
                return None

        with ThreadPoolExecutor(4) as pool:
            self.assertCountEqual(pool.map(take, range(4)), [100000, None, None, None])

    def test_invalid_evidence(self):
        raw = self.card("return")
        for key, value in [
            (b'"v":1', b'"v":true'),
            (b'"rev":15', b'"rev":15,"rev":15'),
            (b'"id":10', b'"id":11'),
            (b"ShopTrial", b"OldTrial"),
            (b'"cut":0', b'"cut":10'),
            (b'"unit":95000', b'"unit":96000'),
            (b'"fee":3000', b'"fee":3001'),
            (b"[9,104000]", b"[14,104000]"),
            (b"[9,104000]", b"[9,99000]"),
            (b"[12,100001]", b"[12,98000]"),
            (b"[12,100001]", b"[15,100001]"),
            (b"[12,100001]", b"[12,true]"),
            (b"[12,100001]", b"[12,100001,0]"),
            (b"ow-history", b"ow-other"),
            (b"98,000", b"97,999"),
        ]:
            self.assertIn(key, raw)
            with self.assertRaises(ValueError):
                agent.parse(raw.replace(key, value, 1), IDENTITY, "peaks")
        for body in [
            raw * 2,
            b" " * 4097,
            raw + b"x",
            self.files["sample/plain/return.html"],
        ]:
            with self.assertRaises(ValueError):
                agent.parse(body, IDENTITY, "peaks")

    def test_dropped_cut(self):
        self.assertEqual(self.observe(1, "first")["status"], "baseline")
        raw = (
            self.card("return")
            .replace(b'"cut":0', b'"cut":12')
            .replace(b"[[9,104000],[12,100001]]", b"[]")
        )
        result = agent.observe(self.db, self.shop, 2, raw)
        self.assertEqual(result["status"], "unknown")
        self.assertFalse(result["check"])


class Trial(unittest.TestCase):
    def test_pixels_and_gaps(self):
        trace = trial.verify(trial.load())
        self.assertEqual(
            [sum(len(t[k]) for t in trace) for k in ("states", "new")], [82, 19]
        )
        self.assertEqual(sum(t["missed"] for t in trace), 5)
        summary = trial.report(trace)
        self.assertEqual([v["shown"] for v in summary.values()], [3, 3, 7, 14, 14])
        self.assertEqual([v["duplicate"] for v in summary.values()], [0, 0, 0, 0, 7])
        self.assertEqual([v["cart"] for v in summary.values()], [3, 3, 7, 14, 21])
        for t in trace:
            self.assertEqual(t["lanes"]["peaks"]["shown"], int(t["live"]))
            for v in t["lanes"].values():
                if v["ok"]:
                    self.assertGreaterEqual(v["visible"], 500)
                    self.assertLess(v["cleared"], 5000)

    def test_declines(self):
        log = trial.load(declines=True)
        trace = trial.verify(log, declines=True)
        self.assertEqual(len(trace), 47)
        self.assertEqual(sum(len(d["states"]) for d in trace), 82)
        self.assertEqual(sum(d["live"] for d in trace), 19)
        measured = trial.report(trace)
        self.assertEqual([d["shown"] for d in measured.values()], [1, 1, 19, 19, 19])
        self.assertEqual([d["duplicate"] for d in measured.values()], [0, 0, 0, 0, 26])
        self.assertEqual(len(log["processes"]), 82 + 4 * 47 + 5)
        log["case"]["reads"][1]["pages"]["two"][1]["html"] += " "
        with self.assertRaises(ValueError):
            trial.verify(log, declines=True)

    def test_all_demo_thresholds(self):
        totals = trial.drop.SEQUENCE
        limits = {v + d for v in set(totals) for d in (-1, 0, 1)}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, raw in kit.samples().items():
                if name.startswith("sample/decreases/"):
                    (folder / Path(name).name).write_bytes(raw)
            for cap in sorted(limits):
                expected = [
                    [i + 2, a, b]
                    for i, (a, b) in enumerate(pairwise(totals))
                    if b <= cap < a
                ]
                self.assertEqual(
                    demo.replay(folder, cap),
                    {
                        "decreases": 45,
                        "matched": len(expected),
                        "revision_before_after": expected,
                    },
                )
            (folder / "01.json").write_bytes((folder / "02.json").read_bytes())
            with self.assertRaises(ValueError):
                demo.replay(folder, 100000)

    def test_final_path(self):
        final = trial.load(again=True)
        self.assertEqual(len(final["processes"]), 82 + 27 * 4 + 5)
        actual = trial.verify(final, again=True)
        self.assertEqual(trial.report(actual), trial.report(trial.verify(trial.load())))
        for i in (0, 1, 10, -1):
            data = trial.load(again=True)
            data["processes"][i][2] = "0" * 64
            with self.assertRaises(ValueError):
                trial.verify(data, again=True)

    def test_tamper(self):
        for key in (
            "unit",
            "truth",
            "rev",
            "earlier",
            "mismatch",
            "time",
            "cart",
            "screen",
            "binding",
            "orders",
            "stop",
        ):
            doc = trial.load()
            row = doc["case"]["reads"][6]
            r = row["steps"][0]
            a = row["attempts"]["peaks"]
            if key == "unit":
                r["change"][1]["unit"] += 1
            if key == "truth":
                r["truth"][1]["after"]["id"] = 11
            if key == "rev":
                r["publish"][1]["revision"] += 1
            if key == "earlier":
                row["pages"]["peaks"][1]["html"] = row["pages"]["two"][1]["html"]
            if key == "mismatch":
                a["read"][1]["above"] = 9
            if key == "time":
                a["claim"][2] += 6000
            if key == "cart":
                a["cart"][1]["sizes"][2][2] += 1
            if key == "screen":
                a["screen"][1][2][1] = "wrong"
            if key == "binding":
                a["claim"][1]["sku"] = "LOC02"
            if key == "orders":
                doc["orders"]["count"] = 1
            if key == "stop":
                doc["case"]["denied"][0][1] = 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                trial.verify(doc)

    def test_kit(self):
        data, html, raw = kit.build()
        self.assertEqual(data, kit.DATA.read_bytes())
        self.assertIn(b"script-src 'sha256-", html)
        self.assertNotIn(b"<script defer", html)
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(raw)) as z,
        ):
            self.assertIsNone(z.testzip())
            z.extractall(tmp)
            root = Path(tmp) / kit.NAME
            self.assertEqual((root / "docs/lantern-peak.ko.html").read_bytes(), html)
            self.assertEqual((root / plugin.ZIP.name).read_bytes(), plugin.package())
            with zipfile.ZipFile(root / plugin.ZIP.name) as p:
                self.assertEqual(set(p.namelist()), set(plugin.FILES))
                self.assertIn(b"history_block", p.read("offerwatch-tag/card.php"))
                self.assertEqual(
                    p.read("offerwatch-tag/peak.php"),
                    (kit.ROOT / "woocommerce/offerwatch-tag/peak.php").read_bytes(),
                )
            lines = (
                (root / "START.ko.md")
                .read_text()
                .split(chr(96) * 3 + "sh\n")[1]
                .split(chr(96) * 3)[0]
                .strip()
                .splitlines()
            )
            records = []
            for line in lines:
                args = shlex.split(line)
                self.assertEqual(
                    args[:4], ["python3", "-I", "-B", "tools/lantern_peak_local.py"]
                )
                records.append(
                    json.loads(
                        subprocess.check_output([sys.executable, *args[1:]], cwd=root)
                    )
                )
            self.assertEqual(
                [r["status"] for r in records if "status" in r],
                ["baseline", "entered", "inside", "returned"],
            )
            self.assertEqual(
                [r["matched_krw"] for r in records if "matched_krw" in r],
                [100000, 98000],
            )
            self.assertEqual(records[-1], {"watching": False})
            for cap, expected in [(100000, 19), (100001, 14), (97000, 7)]:
                raw = subprocess.check_output(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "tools/lantern_peak_demo.py",
                        str(cap),
                    ],
                    cwd=root,
                )
                self.assertEqual(json.loads(raw)["matched"], expected)
