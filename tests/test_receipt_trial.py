"""Independent gates for the live panel, paired exports and opt-in local receiver."""

import io
import json
import os
import subprocess
import sys
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional.woo import receipt_trial as trial
from pilot import display_cli
from pilot.offerwatch.scripts import watch
from tools import receipt_pairs, skill_kit


class ReceiptStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(trial.REPORT.read_bytes())

    def test_grades_and_limits(self):
        totals = trial.verify(self.data)
        self.assertEqual(sum(t["unknown"] for t in totals.values()), 4)
        for suffix in ("", "_data"):
            self.assertEqual(
                totals["guarded" + suffix],
                {
                    "success": 12,
                    "primary": 12,
                    "unknown": 0,
                    "repeated": 0,
                    "wrong": 0,
                    "shown": 12,
                    "acks": 12,
                    "duplicate_keys": 2,
                },
            )
            self.assertEqual(totals["replay" + suffix]["repeated"], 2)
            self.assertEqual(totals["journal" + suffix]["wrong"], 1)
            self.assertEqual(totals["once" + suffix]["shown"], 6)
        self.assertEqual(sum(r["case"] != "high" for r in self.data["rows"]), 15)

    def test_timing_substitution(self):
        changed = deepcopy(self.data)
        row = changed["rows"][1]
        row["screens"]["once"] = row["screens"]["guarded"]
        with self.assertRaisesRegex(RuntimeError, "Unattributed"):
            trial.verify(changed)
        changed = deepcopy(self.data)
        changed["rows"][0]["calls"][0]["guarded"]["requested"] = 3500
        with self.assertRaisesRegex(RuntimeError, "Unattributed"):
            trial.verify(changed)

    def test_refuse_incomplete_or_changed_traces(self):
        for mode in range(7):
            data = deepcopy(self.data)
            rows = data["rows"]
            if mode == 0:
                rows[0]["screens"]["guarded"]["score"]["coverage"] = False
            elif mode == 1:
                rows[0]["calls"][0]["guarded"].pop("ack")
            elif mode == 2:
                rows[4]["cart"][1]["total"] = 90000
            elif mode == 3:
                rows[1]["calls"][0]["journal"]["check"] = "candidate"
            elif mode == 4:
                rows[3]["calls"][1]["guarded"]["used"] = "insert"
            elif mode == 5:
                rows[6]["stop"]["once"] = 4099
            else:
                rows[7]["cutoff"] = 4000
            with self.subTest(mode=mode), self.assertRaises((RuntimeError, ValueError)):
                trial.verify(data)

    def test_paired_effects(self):
        pairs = receipt_pairs.pairs(self.data)
        self.assertEqual(len(pairs), 10)
        for line in pairs:
            a, b = line["a"], line["b"]
            raw = json.dumps(receipt_pairs.study(self.data, a, b)).encode()
            stats = display_cli.compare(raw)
            self.assertEqual(stats["eligible_pairs"], 12)
            self.assertEqual(line["bounds"], stats["B_minus_A_bounds_pp"])
            if b == a + "_data":
                self.assertLessEqual(line["bounds"][0], 0)
                self.assertGreaterEqual(line["bounds"][1], 0)
                self.assertFalse(line["pairs"]["A_only"] or line["pairs"]["B_only"])
            else:
                self.assertGreater(line["bounds"][0], 0)
        with self.assertRaises(ValueError):
            receipt_pairs.study(self.data, "once", "guarded_data")


class LocalInbox(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "watch"
        self.now = 1900000000
        self.run_step("sample")
        (self.root / "second.json").replace(self.root / "cart.json")

    def run_step(self, action="check", **kwargs):
        return watch.run(
            action, self.root, action == "start", lambda: self.now, **kwargs
        )

    def test_default_never_consumed_by_receiver(self):
        self.run_step("start")
        with self.assertRaises(ValueError):
            self.run_step("deposit")
        self.assertEqual(self.run_step()["status"], "candidate")
        self.assertEqual(self.run_step()["status"], "repeat")

    def test_changed_terms_and_receipt_key(self):
        self.run_step("start", handoff=True)
        key = watch.read(self.root, "state")["handoff"]["id"]
        with self.assertRaises(ValueError):
            self.run_step("ack", recorded=key)
        self.assertEqual(self.run_step()["id"], key)
        self.assertEqual(self.run_step("status"), {"status": "pending"})
        cart = watch.read(self.root, "cart")
        watch.write(
            self.root, "cart", dict(cart, revision=3, shipping_krw=1, total_krw=90001)
        )
        self.assertEqual(self.run_step("deposit"), {"status": "above_limit"})
        self.assertFalse((self.root / "inbox.json").exists())
        watch.write(
            self.root,
            "cart",
            dict(cart, revision=4, discount_krw=11000, total_krw=89000),
        )
        msg = self.run_step()
        self.assertEqual((msg["id"], msg["total_krw"]), (key, 89000))
        self.assertTrue(self.run_step("deposit")["inserted"])
        self.assertFalse(self.run_step("deposit")["inserted"])
        with self.assertRaises(ValueError):
            self.run_step("ack", recorded="x" * 32)
        for _ in range(2):
            self.assertEqual(self.run_step("ack", recorded=key), {"status": "accepted"})
        self.assertEqual(self.run_step("deposit"), {"status": "repeat"})

    def test_conflict_revoke_and_expire(self):
        self.run_step("start", handoff=True)
        first = self.run_step()
        cart = watch.read(self.root, "cart")
        watch.write(self.root, "cart", dict(cart, until=cart["until"] - 1))
        self.assertEqual(self.run_step("deposit"), {"status": "conflict"})
        watch.write(self.root, "cart", cart)
        self.assertEqual(self.run_step("deposit"), {"status": "conflict"})
        self.now += 120
        self.assertEqual(self.run_step("deposit"), {"status": "stale"})
        self.now += 3600
        self.assertEqual(
            self.run_step("ack", recorded=first["id"]), {"status": "expired"}
        )
        self.run_step("stop")
        self.assertEqual(
            self.run_step("ack", recorded=first["id"]), {"status": "stopped"}
        )
        self.assertEqual(self.run_step("deposit"), {"status": "stopped"})
        self.assertFalse((self.root / "inbox.json").exists())

    def test_foreign_entry_never_replaced_or_acknowledged(self):
        self.run_step("start", handoff=True)
        watch.write(self.root, "inbox", {"id": "foreign", "until": 1, "total_krw": 1})
        with self.assertRaises(ValueError):
            self.run_step("deposit")
        self.assertEqual(watch.read(self.root, "inbox")["id"], "foreign")
        self.assertEqual(self.run_step()["status"], "ready")
        path = self.root / "inbox.json"
        path.unlink()
        path.symlink_to(self.root / "request.json")
        with self.assertRaises(OSError):
            self.run_step("deposit")

    def test_withdrawal_between_insert_and_ack(self):
        self.run_step("start", handoff=True)
        original = watch.run

        def frozen(action, root, **kw):
            return original(action, root, clock=lambda: 1900000000, **kw)

        def intercept(path, action, *, data):
            original("stop", path)
            return original(action, path, recorded=data.decode())

        with (
            patch.object(watch, "child", side_effect=intercept),
            patch.object(watch, "run", side_effect=frozen),
        ):
            self.assertEqual(
                watch.receive(self.root, False), {"status": "stopped", "inserted": True}
            )
        self.assertTrue((self.root / "inbox.json").exists())
        self.assertEqual(self.run_step(), {"status": "stopped"})

    def test_unpacked_demo_pipe_loss_and_concurrent_receivers(self):
        with zipfile.ZipFile(io.BytesIO(skill_kit.package())) as archive:
            archive.extractall(self.base)
        proc = [
            sys.executable,
            "-I",
            "-B",
            str(self.base / "offerwatch/scripts/watch.py"),
        ]
        demo = json.loads(
            subprocess.check_output(proc + ["recovery-demo"], cwd=self.base, timeout=20)
        )
        self.assertEqual(
            demo,
            {
                "status": "ok",
                "sent": 0,
                "inbox_rows": 1,
                "withheld": "above_limit",
                "inserts": [1, 0],
                "after_ack": "repeat",
            },
        )
        for enabled in (False, True):
            root = self.base / str(enabled)

            def call(action, *opts, data=b"", code=0, dest=root):
                args = [action, "--dir", str(dest), *opts]
                p = subprocess.run(
                    proc + args,
                    input=data,
                    cwd=self.base,
                    timeout=20,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual((p.returncode, p.stderr), (code, b""))
                return json.loads(p.stdout)

            call("sample")
            call("start", "--approved", *(["--handoff"] if enabled else []))
            (root / "second.json").replace(root / "cart.json")
            self.assertEqual(
                trial.invoke(Path(proc[-1]), root, "check", broken=True),
                {"status": "broken"},
            )
            if not enabled:
                self.assertEqual(call("check"), {"status": "repeat"})
                continue
            msg = call("check")
            key = msg["id"].encode()
            for malformed in (b"", key + b"0", b"g" * 32, key + b"\n\n"):
                self.assertEqual(
                    call("ack", data=malformed, code=2), {"status": "invalid"}
                )
            self.assertEqual(
                call("check", "--defer-ack", code=2), {"status": "invalid"}
            )
            with ThreadPoolExecutor(8) as pool:
                entries = list(pool.map(call, ["receive"] * 16))
            self.assertEqual(sum(x.get("inserted", False) for x in entries), 1)
            self.assertTrue(
                all(
                    x["status"] in ("repeat", "accepted") and "id" not in x
                    for x in entries
                )
            )
            self.assertEqual(watch.read(root, "inbox")["id"], msg["id"])
            self.assertEqual(call("check"), {"status": "repeat"})
            self.assertEqual(os.stat(root / "inbox.json").st_mode & 0o777, 0o600)

    def test_abrupt_process_exit_at_storage_boundaries(self):
        # Instrument only this disposable child. End it without unwinding
        # Python or closing the directory lock through the normal control flow.
        child = """
import importlib.util,os,sys
from pathlib import Path
source,folder,phase=sys.argv[1:]
spec=importlib.util.spec_from_file_location("trial",source)
w=importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
original=w.write
def boundary(path,name,value):
    if phase=="before_record" and name=="inbox":
        os._exit(80)
    original(path,name,value)
    if phase=="after_record" and name=="inbox":
        os._exit(81)
    if phase=="after_ack" and name=="state" and value["matched"]:
        os._exit(82)
w.write=boundary
root=Path(folder)
if phase=="after_ack":
    w.run("ack",root,recorded=w.read(root,"inbox")["id"])
else:
    w.receive(root,False)
"""
        with zipfile.ZipFile(io.BytesIO(skill_kit.package())) as archive:
            archive.extractall(self.base)
        script = self.base / "offerwatch/scripts/watch.py"
        for code, phase in enumerate(
            ("before_record", "after_record", "after_ack"), 80
        ):
            root = self.base / phase
            trial.invoke(script, root, "sample")
            trial.invoke(script, root, "start", handoff=True)
            (root / "second.json").replace(root / "cart.json")
            if phase == "after_ack":
                trial.invoke(script, root, "check")
                watch.run("deposit", root)
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    child,
                    str(script),
                    str(root),
                    phase,
                ],
                cwd=self.base,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr), (code, b"", b"")
            )
            self.assertEqual((root / "inbox.json").exists(), phase != "before_record")
            replay = trial.invoke(script, root, "receive")
            expected = (
                {"status": "repeat"}
                if phase == "after_ack"
                else {"status": "accepted", "inserted": phase == "before_record"}
            )
            self.assertEqual(replay, expected)
            self.assertEqual(trial.invoke(script, root, "check"), {"status": "repeat"})
            self.assertEqual(watch.read(root, "inbox")["total_krw"], 90000)
