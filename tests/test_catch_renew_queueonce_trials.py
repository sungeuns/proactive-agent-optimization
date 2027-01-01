"""Offline tamper checks for both store experiments and their distributable."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_queueonce as trial
from optional import catch_renew_queueonce_kit as kit
from optional import catch_renew_queueonce_proof as proof


class Attribution(unittest.TestCase):
    def test_totals(self):
        report = trial.compute()
        self.assertEqual(report, json.loads(trial.OUT.read_bytes()))
        self.assertEqual(
            [
                (d["hits"], d["chances"], d["duplicates"], d["wrong"], d["requests"])
                for d in report["totals"].values()
            ],
            [
                (8, 28, 0, 0, 48),
                (24, 28, 4, 16, 48),
                (25, 28, 4, 0, 84),
                (23, 28, 0, 0, 88),
            ],
        )
        for m in trial.METHODS:
            self.assertEqual(
                report["totals"][m]["hits"],
                sum(r["hits"] for r in report["formats"][m].values()),
            )
        for case in ("before", "take", "lower"):
            self.assertEqual(report["scenes"][case]["queue"]["hits"], 4)
        self.assertEqual(report["scenes"]["spent"]["queue"]["hits"], 0)

    def test_primary_mutations(self):
        for kind in (
            "pixel",
            "sku",
            "time",
            "method",
            "exit",
            "raw",
            "cart",
            "phase",
            "baseline",
            "wrong quantity",
            "template",
            "double",
        ):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                shop = trial.load("first")
                r = shop["scenes"][0]
                b = r["rounds"][0]
                j = b["jobs"]["0"]
                if kind == "pixel":
                    b["frames"][0][0][1] = "OW-A"
                if kind == "sku":
                    r["row"]["sku"] = "OW-C"
                if kind == "time":
                    j["start"] = j["end"]
                if kind == "method":
                    r["arms"][0][1] = "fresh"
                if kind == "exit":
                    j["code"] = 73
                if kind == "raw":
                    r["raw"]["html"] = r["raw"]["json"]
                if kind == "cart":
                    j["cart"]["result"]["total"] += 1
                if kind == "phase":
                    j["decision"] = "queued"
                if kind == "baseline":
                    shop["baseline"][0]["result"]["fee"] = 1
                if kind == "wrong quantity":
                    j["cart"]["result"]["quantity"] = 2
                if kind == "template":
                    shop["lower"][0] = "zero"
                if kind == "double":
                    b["jobs"]["3"]["issue"] = j["issue"]
                trial.audit(shop, False)

    def test_writer_comparison(self):
        study = proof.compute()
        self.assertEqual(
            [
                (study[k]["ack"]["timely"], study[k]["mark"]["timely"])
                for k in proof.SCENES
            ],
            [(4, 4), (0, 4), (0, 0), (4, 4), (4, 4), (0, 0), (0, 0), (0, 0)],
        )

    def test_receipt_requires_correct_writer(self):
        for kind in (
            "writer",
            "price",
            "later",
            "winner",
            "outcome",
            "proof",
            "clock",
            "mask",
        ):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                doc = json.loads(proof.capture.path("first").read_bytes())
                j = doc["shop"]["scenes"][1]["rounds"][-1]["jobs"]["1"]
                if kind == "writer":
                    j["writer"][2] = 0
                if kind == "price":
                    j["amount"] = 99000
                if kind == "later":
                    j["later"]["items"].append({"sku": "OW-A", "event": "H7"})
                if kind == "winner":
                    j["grant"] = "stale"
                if kind == "outcome":
                    j["decision"] = "hold"
                if kind == "proof":
                    doc["sources"].clear()
                if kind == "clock":
                    j["writer"][0] = j["start"]
                if kind == "mask":
                    j.pop("amount")
                    j.pop("issue")
                proof.audit(doc)


class Bundle(unittest.TestCase):
    def test_kit(self):
        raw = kit.bundle()
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(raw)) as z,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 19)
            self.assertEqual(z.read("실습.html"), kit.source(kit.PAGE))
            z.extractall(tmp)

            def run(*args, data=None):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", *args],
                    cwd=tmp,
                    input=data,
                    capture_output=True,
                    check=True,
                    timeout=20,
                ).stdout

            demo = run("demo.py").decode()
            self.assertEqual(demo.count("99,000원"), 2)
            self.assertIn("관심 철회 · 대기 0건", demo)
            self.assertIn("실제 알림·주문 0건", demo)
            Path(tmp, "w.json").write_bytes(run("agent.py", "example"))

            def request(raw):
                return json.loads(run("dispatch.py", "db", "w.json", data=raw))

            for malformed in (
                b"{}",
                b'{"op":"list","op":"list"}',
                b"x" * 4097,
                b"\xff",
            ):
                self.assertEqual(request(malformed), {"state": "hold"})
                self.assertFalse(Path(tmp, "db").exists())
            job = {"sku": "OW-A", "event": "H7", "ttl": 5000, "op": "claim"}
            self.assertEqual(request(json.dumps(job).encode())["state"], "owner")
            self.assertEqual(request(b'{"op":"list","op":"list"}'), {"state": "hold"})
            self.assertEqual(request(b'{"op":"list"}'), {"state": "ready", "items": []})
