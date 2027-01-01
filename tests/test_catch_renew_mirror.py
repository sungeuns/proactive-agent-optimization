import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_mirror as lab
from optional import catch_renew_mirror_cold as cold
from optional import catch_renew_mirror_font as font
from optional import catch_renew_mirror_kit as kit
from optional import catch_renew_mirror_ready as ready
from tools import offerwatch_renew_mirror as merchant


class SharedScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = lab.read("first")
        cls.data = json.loads(lab.OUT.read_bytes())

    def test_two_fresh_stores_all_routes_and_actual_carts(self):
        self.assertEqual(lab.compute(), self.data)
        self.assertEqual(len(self.data["rows"]), 460)
        for cell in self.data["totals"]:
            self.assertEqual(cell["eligible"], 40)
            self.assertEqual(cell["gets"], 1107)
            self.assertEqual(cell["errors"], 179)
            self.assertEqual(cell["counts"]["quiet"], 6)
            self.assertEqual(cell["counts"].get("wrong", 0), 0)
        for row in self.data["rows"]:
            if row["status"] == "shown":
                self.assertTrue(row["eligible"] and row["cart"] and row["candidate"])
                self.assertTrue(0 <= row["latencyMs"] < 3000)
            if row["scene"] in ("flat", "withdraw"):
                self.assertFalse(row["candidate"] or row["cart"])
            if row["scene"] in ("outage", "late"):
                self.assertEqual(row["status"], "miss")
        for pair in self.data["pairs"]:
            self.assertEqual(
                sum(pair[k] for k in ("both", "gained", "lost", "neither")), 40
            )

    def test_ordered_change_is_only_signal_during_gap(self):
        for row in self.data["rows"]:
            if row["scene"] in ("gap", "delay"):
                self.assertEqual(row["candidate"], row["method"] == "journal")
            if row["scene"] == "fee" and row["method"] != "rotate":
                self.assertTrue(row["cart"])
                self.assertEqual(row["status"], "quiet")

    def test_mutated_public_evidence_never_reaches_agent(self):
        case = deepcopy(self.first["runs"][0])
        r = next(v for v in case["lanes"] if v["method"] == "journal")
        emitted, _ = lab.reconstruct(case, False)
        events = emitted["journal", r["format"]]
        for corrupt in ["received", "file", "candidate", "issued"]:
            bad = deepcopy(r)
            if corrupt == "received":
                bad["received"][1][-1] = "f" * 64
            if corrupt == "file":
                bad["file"][1] = "f" * 64
            if corrupt == "candidate":
                bad["candidate"][1] = "RP-02"
            if corrupt == "issued":
                bad["issued"][0] = case["start"] * lab.MS
            with self.assertRaises(ValueError):
                lab.device(case, bad, events, iter(self.first["metrics"]))

    def test_screen_evidence_rejects_unknown_false_positive_and_short(self):
        c = self.first["runs"][0]
        r = next(v for v in c["lanes"] if v["method"] == "journal")

        def verdict(frames, eligible=True):
            return lab.shop.visible(r, frames, c["start"] * lab.MS, c["sku"], eligible)[
                0
            ]

        self.assertEqual(verdict(c["frames"]), "short")
        self.assertEqual(verdict(c["frames"], False), "wrong")
        frames = deepcopy(c["frames"])
        frames[1][r["screen"]][1] = "unknown"
        self.assertEqual(verdict(frames), "unknown")

    def test_first_paint_trials_are_independent(self):
        for study in (cold, font):
            data = study.compute()
            self.assertEqual(data, json.loads(study.OUT.read_bytes()))
            self.assertEqual(len(data["rows"]), 40)
            self.assertEqual(sum(data["pairs"].values()), 20)
            for row in data["rows"]:
                if row["status"] == "shown":
                    self.assertGreaterEqual(row["visibleSpanMs"], 1000)
                self.assertTrue(row["eligible"])
                self.assertEqual(row["sku"], "RP-03")

    def test_kit_works_offline_with_real_threshold_options(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
        ):
            self.assertIsNone(z.testzip())
            z.extractall(tmp)

            def execute(*args):
                return json.loads(
                    subprocess.check_output(
                        [sys.executable, "-I", "-B", "-S", "replay.py", *args], cwd=tmp
                    )
                )

            quiet = {"latest": 0, "ordered": 0, "duplicate": 0}
            self.assertEqual(execute(), quiet | {"ordered": 1})
            for args in [
                ("--cap", "99999"),
                ("--withdraw",),
                ("--below-start",),
                ("--at", "1798627781000"),
            ]:
                self.assertEqual(execute(*args), quiet)
            f = Path(tmp) / "trial.csv"
            f.write_bytes(
                merchant.sample().replace(b"3,1,RP-02,100000,", b"3,1,RP-02,99999,")
            )
            user = ["--csv", str(f), "--at", "1798627780000"]
            self.assertEqual(
                execute(*user, "--below-start"), quiet | {"latest": 1, "ordered": 1}
            )
            self.assertEqual(execute(*user), quiet | {"ordered": 1})

    def test_prepared_repeat_costs_and_matching_denominators(self):
        data = json.loads(ready.OUT.read_bytes())
        self.assertEqual(data, ready.compute())

        def key(row):
            return tuple(
                row[k]
                for k in ("store", "sku", "scene", "method", "format", "eligible")
            )

        self.assertEqual(
            list(map(key, data["rows"])), list(map(key, self.data["rows"]))
        )
        times = data["timingByRow"]
        self.assertEqual(len(times), 460)
        for row, t in zip(data["rows"], times, strict=True):
            self.assertEqual(t["cartWire"] > 0, row["cart"])
            self.assertEqual(t["candidateAtMs"] is not None, row["candidate"])
            if row["status"] == "shown":
                self.assertGreaterEqual(t["visibleSpanMs"], 1000)
                self.assertGreaterEqual(t["issuedMs"], t["candidateAtMs"])
                self.assertGreaterEqual(t["candidateAtMs"], t["deviceAtMs"])
                self.assertLessEqual(t["issuedMs"] + t["paintMs"], row["latencyMs"])
            if not row["eligible"]:
                self.assertIsNone(t["issuedMs"])
        for cell in data["totals"]:
            self.assertEqual(cell["httpIncludingCart"], cell["wire"] + cell["cartWire"])
            self.assertEqual(
                sum(cell["shownByScene"].values()), cell["counts"].get("shown", 0)
            )
        self.assertEqual(len({c["gets"] for c in data["totals"]}), 1)
