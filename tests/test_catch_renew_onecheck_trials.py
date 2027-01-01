"""Reconcile raw controls, baseline counts, individual pixels, and the offline kit."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from optional import catch_renew_onecheck as audit
from optional import catch_renew_onecheck_kit as kit
from tools import offerwatch_renew_onecheck_measure as scanner


class Experiment(unittest.TestCase):
    def test_results(self):
        evidence = audit.compute()
        self.assertEqual(evidence, json.loads(audit.OUT.read_bytes()))
        arms = evidence["arms"]
        self.assertEqual(
            [
                (arms[t]["requests"], arms[t]["hits"], arms[t]["duplicates"])
                for t in audit.METHODS
            ],
            [(144, 8, 136), (144, 8, 0), (4, 4, 0), (12, 8, 4), (8, 8, 0)],
        )
        for c, n in zip(("OW-C", "OW-F", "OW-G"), (4, 4, 0), strict=True):
            self.assertEqual(
                (arms[c]["trials"], arms[c]["shown"], arms[c].get("requests", 0)),
                (4, 0, n),
            )

    def test_counterfactual_against_observed(self):
        sums = Counter()
        for mode in audit.PINS:
            shop = audit.load(mode)
            for fmt in audit.FORMATS:
                lines = [",".join(scanner.HEADER)]
                for i, stage in enumerate(shop["stages"][:3], 1):
                    (run,) = [
                        r
                        for r in stage["records"]
                        if r["method"] == "all" and r["format"] == fmt
                    ]
                    rows = run["results"]
                    (event,) = {r["key"] for r in rows}
                    self.assertEqual({r["result"] for r in rows}, {"won"})
                    lines.append(f"{i},{event},{len(rows)},0,0")
                raw = ("\n".join(lines) + "\n").encode()
                self.assertEqual(raw, kit.engine()["checks.csv"])
                sums.update(scanner.calculate(raw))
        observed = audit.compute()["arms"]
        for field, arm in zip(
            ["checks", "ifOnePerRevision", "ifOnePerApprovedEvent"],
            ["all", "revision", "event"],
            strict=True,
        ):
            self.assertEqual(sums[field], observed[arm]["requests"])

    def test_withdraw_first_result(self):
        for kind in (
            "order",
            "label",
            "cart",
            "claim",
            "term",
            "metric",
            "format",
            "issue",
            "tag",
            "extra",
            "clock",
        ):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                shop = audit.load("first")
                rec = shop["stages"][0]["records"][0]
                proc = rec["results"][0]
                if kind == "order":
                    shop["stages"].reverse()
                if kind == "label":
                    rec["frames"][0][0][1] = "OW-A"
                if kind == "cart":
                    proc["cart"]["result"]["shipping"] = 4001
                if kind == "claim":
                    proc["claim"] = [0, 1, "owner"]
                if kind == "term":
                    rec["row"]["until"] += 1000
                if kind == "metric":
                    shop["metrics"][9][0] = 0
                if kind == "format":
                    rec["format"] = "json"
                if kind == "issue":
                    del proc["issue"]
                if kind == "tag":
                    proc["issue"][2] = True
                if kind == "extra":
                    rec["results"].append(proc)
                if kind == "clock":
                    proc["returned"] = proc["wake"]
                audit.audit(shop, False, defaultdict(Counter), defaultdict(list))

    def test_rules_for_continuous_display(self):
        start = 200000

        def run(ms):
            frames = [
                [[start + i * audit.MS, "OW-A" if 0 < i < 600 else "blank"]] * 12
                for i in ms
            ]
            return audit.screen(
                {"start": start, "last": start + 600 * audit.MS, "frames": frames},
                0,
                {"issue": [start]},
                "OW-A",
                900,
            )[1]

        self.assertTrue(run([0, 50, 150, 250, 350, 450, 550, 600]))
        self.assertFalse(run([0, 50, 151, 250, 350, 450, 550, 600]))
        self.assertFalse(run([0, 51, 150, 250, 350, 450, 550, 600]))

    def test_format_parity(self):
        doc = audit.load("first")["stages"][0]["records"]
        for fmt in audit.FORMATS:
            raw = next(r["raw"] for r in doc if r["format"] == fmt)
            self.assertEqual(audit.offer.read(raw, fmt)["event"], "H7")
            for invalid in [
                raw.replace("H7", "H 7"),
                raw.replace("H7", ""),
                raw.replace("H7", "X" * 65),
                raw * 2,
                raw.replace("96000", "96001", 1)
                if fmt == "json"
                else raw.replace("96,000", "96,001", 1),
            ]:
                with self.assertRaises(ValueError):
                    audit.offer.read(invalid, fmt)
            with self.assertRaises(ValueError):
                audit.offer.read(raw, "html" if fmt == "json" else "json")
        with self.assertRaises(ValueError):
            audit.offer.read('{"identifier":"BAD",' + raw[1:], "json")


class Kit(unittest.TestCase):
    def test_extracted(self):
        body = kit.bundle()
        self.assertEqual(len(kit.engine()), 19)
        with (
            tempfile.TemporaryDirectory() as td,
            zipfile.ZipFile(io.BytesIO(body)) as z,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("실습.html"), kit.source(kit.PAGE))
            z.extractall(td)

            def run(name, *args, data=b""):
                return subprocess.run(
                    [sys.executable, "-B", "-I", "-S", name, *args],
                    cwd=td,
                    input=data,
                    capture_output=True,
                    check=True,
                    timeout=25,
                ).stdout

            self.assertIn("실제 발송 0건", run("demo.py").decode())
            self.assertEqual(json.loads(run("measure.py", "checks.csv"))["checks"], 36)
            Path(td, "w.json").write_bytes(run("agent.py", "example"))
            for raw in (
                b'{"op":"claim","op":"claim","sku":"OW-A","event":"H7","ttl":600}',
                b"!" * 4097,
                b"\xff",
            ):
                self.assertEqual(
                    json.loads(run("share.py", "db", "w.json", data=raw)),
                    {"state": "hold"},
                )
                self.assertFalse(Path(td, "db").exists())
            self.assertEqual(
                json.loads(run("inbox.py", "db", "w.json", "check")),
                {"state": "hold", "items": []},
            )
