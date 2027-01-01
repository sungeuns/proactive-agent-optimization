"""Check independent reconstruction, negative evidence and offline packaging."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_tracegap as t
from optional import catch_renew_tracegap_kit as kit


class Timelines(unittest.TestCase):
    def test_original_captures_and_controls(self):
        doc = t.compute()
        self.assertEqual(doc, json.loads(t.OUT.read_bytes()))
        for run in doc["runs"]:
            self.assertEqual(run["proof"]["guest"]["requests"], 384)
            for fmt in ("html", "json"):
                for scene in ("partial", "outage"):

                    def counts(m, run=run, scene=scene, fmt=fmt):
                        return run["cases"][f"{scene}-{fmt}-{m}"]["counts"]

                    self.assertEqual(counts("now")["wrong"], 16)
                    expected = (47, 6, 0) if scene == "partial" else (16, 2, 31)
                    for m in ("adaptive", "missing", "all"):
                        c = counts(m)
                        self.assertEqual(
                            (c["confirmed"], c["visible"], c["held"]), expected
                        )
                        self.assertEqual(c["wrong"] + c.get("falseDisplay", 0), 0)
                        self.assertEqual(c["targets"], 47)
                        self.assertEqual(c["faceTargets"], 6)
                    self.assertEqual(
                        counts("adaptive")["rows"], 26 if scene == "partial" else 127
                    )
                    self.assertEqual(counts("all")["rows"], 256)
                    self.assertEqual(
                        counts("once")["confirmed"], 47 if scene == "partial" else 1
                    )
                    self.assertEqual(
                        counts("skip")["wrong"], 1 if scene == "partial" else 0
                    )

    def test_either_answer_is_possible_for_each_remaining_hold(self):
        for mode in t.PINS:
            bench = t.load(mode)["bench"]
            records = [case["board"]["result"]["rows"] for case in bench]
            data, archive = t.design.mask("outage", records)
            for (sku, r), obs in archive.items():
                if obs is not None:
                    data[sku][r - 1] = obs
            missing_price = missing_stock = 0
            for sku, h in data.items():
                cap = t.wave.unit(sku) + 4000
                if sku == "OW-G" or t.verdict(h, cap, "all") != "hold":
                    continue
                positive, negative = h.copy(), h.copy()
                if h[1] == (None, 1):
                    missing_price += 1
                    positive[1], negative[1] = (cap + 1, 1), (cap, 1)
                else:
                    self.assertEqual(h[2], (cap, None))
                    missing_stock += 1
                    positive[2], negative[2] = (cap, 1), (cap, 0)
                self.assertEqual(t.verdict(positive, cap, "all"), "yes")
                self.assertEqual(t.verdict(negative, cap, "all"), "no")
            self.assertEqual((missing_price, missing_stock), (16, 15))

    def fail_if_changed(self, mutate):
        doc = t.load("first")
        row = next(r for r in doc["trials"] if r["method"] == "adaptive")
        mutate(row)
        with self.assertRaises(ValueError):
            t.audit(doc, False)

    def test_unavailable_is_not_a_known_restock(self):
        self.fail_if_changed(lambda r: r["status"].update({"OW-C": "yes"}))

    def test_revoked_sku_does_not_enter_candidates(self):
        self.fail_if_changed(lambda r: r["status"].update({"OW-G": "yes"}))

    def test_no_budget_in_public_lookups(self):
        self.fail_if_changed(
            lambda r: r["lookups"][0].__setitem__(2, '[["OW-A",2,100000]]')
        )

    def test_missing_source_no_invented_answer(self):
        self.fail_if_changed(lambda r: r["lookups"][0].__setitem__(3, "[]"))

    def test_no_private_read_before_lookup(self):
        self.fail_if_changed(lambda r: r.update(opened=r["since"]))

    def test_no_shortened_service_delay(self):
        self.fail_if_changed(
            lambda r: r["service"][0].__setitem__(1, r["service"][0][0] + 39 * t.MS)
        )

    def test_unobserved_screen_cannot_count(self):
        self.fail_if_changed(lambda r: r["frames"].pop())

    def test_no_self_attestation(self):
        doc = t.load("first")
        doc["bench"][1]["cart"][0]["result"]["total"] -= 1
        with self.assertRaises(ValueError):
            t.audit(doc, False)


class Distribution(unittest.TestCase):
    def test_portable_file_and_examples(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
                self.assertIsNone(z.testzip())
                z.extractall(root)

            def run(*args):
                return subprocess.check_output(
                    [sys.executable, "-I", "-B", "-S", *args], cwd=root, timeout=15
                )

            demo = json.loads(run("demo.py"))
            self.assertEqual([d["sku"] for d in demo["accepted"]], ["OW-A", "OW-F"])
            self.assertEqual(demo["sent"] + demo["duplicates"], 0)
            report = json.loads(
                run("gaps.py", "recover", "journal.csv", "archive.csv", "--report")
            )
            self.assertEqual(report["rounds"], demo["requested"])
            self.assertFalse(report["unresolved"])
            self.assertEqual(
                run("gaps.py", "recover", "journal.csv", "archive.csv"),
                (root / "archive.csv").read_bytes(),
            )
            self.assertEqual(
                [
                    r["status"]
                    for r in json.loads(
                        run("gaps.py", "check", "example.csv", "--cap", "100000")
                    )
                ],
                ["hold", "hold", "yes", "no", "hold", "no", "hold"],
            )

    def test_boundary_without_extra_line(self):
        # 64 x 64 records plus the header, lengthened with well-formed amounts.
        groups = {f"{i:02}": [(1, 1)] * 64 for i in range(64)}
        raw = t.gaps.render(groups)
        n = 65537 - len(raw)
        self.assertTrue(0 < n <= 4096 * 8)
        lines = raw.rstrip().splitlines()
        for i in range(1, len(lines)):
            d = min(n, 8)
            lines[i] = lines[i][:-2] + b"0" * d + b",1"
            n -= d
        full = b"\n".join(lines)
        self.assertEqual(len(full), 65536)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "gaps.py").write_bytes(kit.engine()["gaps.py"])
            (root / "a.csv").write_bytes(full)
            out = subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "gaps.py",
                    "recover",
                    "a.csv",
                    "a.csv",
                ],
                cwd=root,
                timeout=15,
            )
            self.assertEqual(out, full)
