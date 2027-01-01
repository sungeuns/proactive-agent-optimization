"""Exercise private pipes across independent DB connections in the actual kit."""

import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_gap_session as run

agent = run.cli.agent
w = run.w


class LocalHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = run.page.package()
        with zipfile.ZipFile(io.BytesIO(cls.bundle)) as z:
            cls.products = w.read(z.read("products.json"))
            cls.bills = w.read(z.read("bills.json"))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.db = root / "session.db"
        self.kit = root / run.page.ARCHIVE
        self.kit.write_bytes(self.bundle)
        self.argv = [sys.executable, "-I", "-B", "-S", str(self.kit), "discover"]
        self.cmd = [*self.argv, "session", str(self.db)]
        t = agent.now()
        cfg = run.cli.example(t)
        cfg.update(rows=[], allow_catalog=True)
        cfg["policy"].update(slots_ms=[t], visits=1, reserve_ms=30000, consent=True)
        agent.device(self.db, "start", cfg, clock=lambda: t - 1)
        self.ticket = agent.device(self.db, "take", clock=lambda: t)["ticket"]

    def frame(self, op, **data):
        return (
            w.encode({"op": op, "data": {"ticket": self.ticket, **data}}).encode()
            + b"\n"
        )

    def test_live_cancellation_and_reuse(self):
        with subprocess.Popen(
            self.cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as p:

            def ask(op, **data):
                p.stdin.write(self.frame(op, **data))
                p.stdin.flush()
                return w.read(p.stdout.readline())

            self.assertEqual(ask("guard")["status"], "current")
            self.assertEqual(
                ask("scan", products=self.products, checked_ms=agent.now()),
                {"status": "checkouts", "skus": ["WX-1", "WX-4"]},
            )
            bill = self.bills["WX-1"] | {"checked_ms": agent.now()}
            info = ask("quote", **bill)
            self.assertIsNone(info["announced_end_ms"])
            self.assertEqual(info["total"], 99000)
            self.assertEqual(ask("quote", **bill), {"status": "spent"})
            cancelled = subprocess.run(
                [*self.argv, "cancel", str(self.db)],
                capture_output=True,
                timeout=5,
                check=True,
            )
            self.assertEqual(w.read(cancelled.stdout), {"status": "cancelled"})
            self.assertEqual(
                ask("quote", **self.bills["WX-4"], checked_ms=agent.now()),
                {"status": "cancelled"},
            )
            self.assertEqual(ask("guard"), {"status": "cancelled"})
            p.stdin.close()
            self.assertEqual(p.wait(timeout=4), 0)
            self.assertEqual(p.stderr.read() + p.stdout.read(), b"")

    def test_reject_cross_scope_and_stop_on_error(self):
        for raw in (
            self.frame("take"),
            self.frame("cancel"),
            self.frame("start"),
            self.frame("guard", path="other.db"),
            None,
            b'{"op":"scan","op":"guard","data":{}}' + b"\n",
            b" " * 131073 + b"\n",
            b"\n",
            b"null\n",
        ):
            if raw is None:
                raw = self.frame(
                    "scan", products=[{"sku": "WX-1"}], checked_ms=agent.now()
                )
            p = subprocess.run(
                self.cmd,
                input=raw + self.frame("guard"),
                capture_output=True,
                timeout=5,
                check=False,
            )
            self.assertEqual(
                (p.returncode, p.stdout, p.stderr), (2, b'{"status":"hold"}\n', b"")
            )
        self.assertEqual(
            agent.device(self.db, "guard", {"ticket": self.ticket})["status"], "current"
        )

    def test_incomplete_frame_refuses_unterminated_packet(self):
        p = subprocess.run(
            self.cmd,
            input=self.frame("guard").rstrip(),
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(p.returncode, 2)
        self.assertEqual(w.read(p.stdout), {"status": "hold"})

    def test_evidence_rejects_lost_and_inconsistent_trials(self):
        original = json.loads(run.FILE.read_bytes())
        stats = run.verify(original)
        for b in run.BUDGETS:
            self.assertEqual(len(stats[b]["ratios"]), 4)
        for change in ("order", "missing", "time", "proof", "digest"):
            data = copy.deepcopy(original)
            first = data["records"][0]
            if change == "order":
                first["mode"] = "session"
            elif change == "missing":
                first["events"].pop()
            elif change == "time":
                first["events"][2][0] = 0
            elif change == "proof":
                first["events"][2][1] = "ordered"
            else:
                data["pins"]["runner"] = "different"
            with self.assertRaises(ValueError):
                run.verify(data)
