"""Cross-check the corrected receiver and the exact executable in the practice kit."""

import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path

from optional import catch_renew_reopen_kit as kit
from optional import catch_renew_reopen_plus as lab
from tools.offerwatch_renew_runner_host import Receiver

app = kit.agent
w = app.w
KEY = ["PocketLab", "CL-101", "63122"]


class AdditionalHistory(unittest.TestCase):
    def test_one_change_between_the_two_executables(self):
        with (
            zipfile.ZipFile(io.BytesIO(lab.build.base.package())) as a,
            zipfile.ZipFile(io.BytesIO(lab.build.package())) as b,
        ):
            self.assertEqual(a.namelist(), b.namelist())
            changed = [n for n in a.namelist() if a.read(n) != b.read(n)]
            self.assertEqual(changed, [lab.build.CORE])
            code = b.read(changed[0]).decode()
            self.assertEqual(
                code.replace(lab.build.ENTRY + lab.build.KEEP, lab.build.ENTRY),
                a.read(changed[0]).decode(),
            )

    def test_display_confirmation_and_old_control(self):
        previous = lab.prior.verified()
        follow = lab.verified()
        self.assertEqual(
            [
                r["hit"]
                for r in previous
                if r["mode"] == "last" and r["scene"] == "late"
            ],
            [0, 0],
        )
        self.assertEqual(
            [r["hit"] for r in follow if r["mode"] == "last"], [1, 0, 0, 1]
        )
        self.assertEqual(sum(x["wrong"] for x in follow), 0)
        self.assertEqual(sum(x["samples"] for x in follow), 2810)
        self.assertEqual(sum(x["ack"] for x in follow), 12)

    def test_same_revision_does_not_extend_the_deadline(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp).resolve()
            clients = []
            for k, b in enumerate((lab.build.base, lab.build)):
                tool = root / b.APP.name
                tool.write_bytes(b.package())
                path = root / f"{k}.db"
                t = w.now()
                w.start(
                    path,
                    app.r.csv(KEY, [[1, t - 3000, 95000, 4000, True, t + 9000]]),
                    100000,
                    True,
                )
                h = stack.enter_context(Receiver(tool, path))
                self.assertEqual(h.request("read"), w.EMPTY)
                clients.append((h, path))
            t = w.now()
            cut = t + 330
            rows = [
                [2, t - 1100, 100000, 4000, True, t + 10000],
                [3, t - 500, 96000, 4000, True, cut],
            ]
            for h, _ in clients:
                self.assertEqual(
                    h.request("defer", docs=app.page(KEY, rows, "html"))["at"], cut
                )
            time.sleep(max(0, (cut - w.now()) / 1000))
            for i, (h, path) in enumerate(clients):
                changed = rows[:-1] + [rows[-1][:5] + [cut + 15000]]
                self.assertEqual(
                    h.request("refresh", docs=app.page(KEY, changed, "last")),
                    app.r.HOLD,
                )
                self.assertEqual(
                    h.request("refresh", docs=app.page(KEY, rows, "last"))["at"],
                    cut + 800,
                )
                self.assertEqual(h.request("claim", ttl=2500), w.EMPTY)
                with w.local(path, readonly=True) as d:
                    self.assertEqual(d["rows"][-1], rows[-1])
                    self.assertEqual(
                        [row[0] for row in d["rows"]], ([1, 3], [1, 2, 3])[i]
                    )
                self.assertEqual(h.crash(), -9)
                stack.enter_context(h)
            time.sleep(max(0, (cut + 800 - w.now()) / 1000))
            rows.append([4, w.now(), 96000, 4000, True, cut + 20000])
            for i, (h, path) in enumerate(clients):
                msg = h.request("refresh", docs=app.page(KEY, rows, "last"))
                self.assertEqual(msg["status"], ("incomplete", "ask")[i])
                self.assertEqual(h.request("read"), w.EMPTY)

    def test_embedded_demo_runs_outside_the_project(self):
        with (
            tempfile.TemporaryDirectory(prefix="연장 실습 ") as tmp,
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read(lab.build.APP.name), lab.build.package())
            z.extractall(tmp)
            cmd = [sys.executable, "-B", "-I", "-S"]

            def invoke(*args):
                child = subprocess.run(
                    cmd + list(args),
                    capture_output=True,
                    cwd=tmp,
                    check=True,
                    timeout=15,
                )
                self.assertEqual(child.stderr, b"")
                return json.loads(child.stdout)

            sample = invoke(kit.APP.name, "page", "63122.csv", "marked")
            self.assertEqual(sample, app.page(*w.parse(kit.sample()), "marked"))
            self.assertTrue(invoke(kit.APP.name, "demo")["restarted"])
            replay = invoke("try.py", "--json")
            self.assertEqual(
                [v["inbox"] for v in replay["cases"]], ["ready", "empty", "empty"]
            )

    def test_embedded_record_mutation_fails(self):
        data = json.loads(lab.OUT.read_bytes())
        data["trial"]["cases"][0]["lanes"][0]["crash"] = 0
        with self.assertRaises(ValueError):
            lab.audit(data)
