import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_freshgroup as study
from optional import catch_renew_freshgroup_capacity as capacity
from optional import catch_renew_freshgroup_kit as kit


def record(doc, scene="one", method="alone"):
    return next(
        row
        for row in doc["trials"]
        if row["scene"] == scene and row["method"] == method
    )


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study.compute()
        cls.groups = cls.data["groups"]

    def test_digest_and_ledger(self):
        self.assertEqual(json.loads(study.OUT.read_bytes()), self.data)
        self.assertEqual(self.data["reference"]["cart"]["cartCalls"], 256)
        self.assertEqual(self.data["reference"]["full"]["items"], 256)

    def test_total_cost(self):
        for scene, methods in self.groups.items():
            for name, stages in methods.items():
                with self.subTest(scene=scene, method=name):
                    total = stages["total"]
                    for k in (
                        "requests",
                        "wireBytes",
                        "deviceBytes",
                        "reads",
                        "queries",
                        "phpUs",
                    ):
                        self.assertEqual(
                            total[k],
                            sum(stages[x][k] for x in ("initial", "final", "publish")),
                        )
                    self.assertEqual(
                        total["bothBytes"], total["wireBytes"] + total["deviceBytes"]
                    )
                    self.assertEqual(
                        total["deviceRequests"], 4 * study.plan.SIZES[scene]
                    )
                    self.assertEqual(total["decisions"], 64 * total["deviceRequests"])
                    if name not in ("ttl", "proof"):
                        self.assertEqual(total["right"], total["decisions"])

    def test_approval_and_burst(self):
        g = self.groups["burst"]
        self.assertEqual(g["alone"]["total"]["reads"], 256)
        self.assertEqual(g["local"]["total"]["reads"], 4)
        self.assertEqual(g["shared"]["total"]["reads"], 4)
        self.assertLess(
            g["local"]["total"]["deviceBytes"], g["shared"]["total"]["deviceBytes"]
        )
        for name in study.plan.METHODS:
            c = g[name]["final"]
            self.assertEqual(c["displayOpportunities"], 12)
            self.assertEqual(c["badDisplay"], 4 if name == "ttl" else 0)
            if name != "alone":
                self.assertEqual(c["timely"], 12)

    def test_separate_baselines(self):
        g = self.groups["split"]
        self.assertEqual(g["local"]["initial"]["reads"], 8)
        self.assertEqual(g["local"]["final"]["reads"], 2)
        self.assertEqual(g["keyed"]["final"]["reads"], 8)
        self.assertEqual(self.groups["spread"]["local"]["final"]["reads"], 8)

    def test_silence_is_ambiguous(self):
        for method in ("ttl", "proof", "shared", "local"):
            good = self.groups["quiet"][method]["final"]
            stale = self.groups["silent"][method]["final"]
            self.assertEqual(good["wrong"], 0)
            self.assertEqual(stale["wrong"], 256 if method in ("ttl", "proof") else 0)

    def test_lost_response_charged(self):
        for stages in self.groups["lost"].values():
            self.assertEqual(stages["final"]["lost"], 2)
            self.assertGreaterEqual(stages["final"]["reads"], 4)
            self.assertEqual(stages["final"]["wrong"], 0)

    def test_log_replay(self):
        for rows in capacity.compute().values():
            for item in rows.values():
                self.assertEqual(item["predicted"]["byGroup"], item["actual"]["local"])
                self.assertEqual(item["predicted"]["byBase"], item["actual"]["keyed"])
            c = rows["burst"]["workers"]
            self.assertEqual(c["1"], c["measured"])
            self.assertEqual(c["64"], 64)
            self.assertGreater(c["16"], c["1"])

    def test_wrong_format_assignment(self):
        doc = study.load("first")
        record(doc)["formats"] = ["json"]
        with self.assertRaisesRegex(ValueError, "input formats"):
            study.audit(doc, False)

    def test_origin_omission(self):
        doc = study.load("first")
        record(doc)["waves"][-1]["events"][0]["result"]["rows"]["OW-F"][2] = 0
        with self.assertRaisesRegex(ValueError, "public charges"):
            study.audit(doc, False)

    def test_registration_uses_an_independent_base(self):
        doc = study.load("first")
        w = record(doc, "split", "alone")["waves"][1]
        w["clients"][0][14] = "edit"
        with self.assertRaisesRegex(ValueError, "encoding"):
            study.audit(doc, False)

    def test_no_replay_without_receipt(self):
        doc = study.load("first")
        record(doc)["waves"][-1]["clients"][0][4] = 0
        with self.assertRaisesRegex(ValueError, "unsourced"):
            study.audit(doc, False)

    def test_tampered_wire(self):
        doc = study.load("first")
        record(doc)["waves"][-1]["clients"][0][10] += 1
        with self.assertRaisesRegex(ValueError, "device wire"):
            study.audit(doc, False)

    def test_tampered_screen(self):
        doc = study.load("first")
        record(doc, "burst", "alone")["waves"][-1]["frames"][0][0][0] = 0
        with self.assertRaisesRegex(ValueError, "frame time"):
            study.audit(doc, False)

    def test_pack(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()), set(kit.engine()) | {"실습.html"})
            z.extractall(folder)
            before = set(Path(folder).iterdir())

            def run(name, *args, data=None):
                return subprocess.check_output(
                    [sys.executable, "-B", "-I", "-S", name, *args],
                    input=data,
                    cwd=folder,
                    timeout=12,
                ).decode()

            demo = run("demo.py")
            self.assertEqual(demo.count("복원 16대"), 2)
            self.assertIn("실제 알림 0건", demo)
            self.assertIn("구매 불가", run("change_demo.py"))
            audit = json.loads(
                run("audit.py", "--extra-bytes", "35000", data=z.read("arrivals.csv"))
            )
            self.assertEqual(audit["maxExtraBytesForTie"], 34560)
            self.assertGreater(
                audit["models"]["byGroup"]["bothBytes"],
                audit["models"]["alone"]["bothBytes"],
            )
            self.assertEqual(before, set(Path(folder).iterdir()))
