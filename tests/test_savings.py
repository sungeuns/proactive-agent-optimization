"""Private baseline, exact amounts and existing one-shot controls."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import LIMIT, Agent
from pao.demo import offer
from pao.savings import ceiling, propose_drop
from tools import catalog, drop

ROOT = Path(__file__).resolve().parents[1]
START = "2030-01-01T00:00Z"
END = "2030-01-01T01:00Z"


class SavingsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "private-location"
        shutil.copytree(ROOT / "examples/catalog", self.folder)

    def test_exact_floor(self):
        for n in (1, 2, 3, 99, 100, 101, 80001, LIMIT):
            for percent in range(1, 100):
                if n * (100 - percent) < 100:
                    with self.assertRaises(ValueError):
                        ceiling(n, percent)
                else:
                    limit = ceiling(n, percent)
                    self.assertGreaterEqual(100 * (n - limit), percent * n)
                    self.assertLess(100 * (n - limit - 1), percent * n)
        for a, b in (
            (True, 10),
            (100, True),
            (1, 0),
            (1, 100),
            (100, 20.0),
            (0, 1),
            (LIMIT + 1, 20),
        ):
            with self.assertRaises(ValueError):
                ceiling(a, b)

    def test_one_shot_survives_reopen(self):
        path = self.folder / "watch.db"
        agent = Agent(path, lambda: 100)
        base = offer(1, 80001, until=160)
        for kwargs in [
            {"approved": False},
            {"approved": 1},
            {"stock": False},
            {"until": 100},
        ]:
            ok = kwargs.pop("approved", True)
            with self.assertRaises(ValueError):
                propose_drop(
                    agent,
                    {**base, **kwargs},
                    "local",
                    approved=ok,
                    percent=20,
                    expires=150,
                )
        sid = propose_drop(agent, base, "local", approved=True, percent=20, expires=150)
        self.assertEqual(
            agent.decide(sid, base, 1, "setup", activate=True), "duplicate"
        )
        agent = Agent(path, lambda: 110)
        self.assertEqual(agent.watch(sid)["ceiling"], 64000)
        for v, total in ((2, 100000), (3, 80000), (4, 64001)):
            self.assertEqual(
                agent.decide(sid, offer(v, total, until=140), v, str(v)), "ineligible"
            )
        self.assertEqual(
            agent.decide(sid, offer(5, 64000, until=140), 5, "a"), "recorded"
        )
        self.assertEqual(
            agent.decide(sid, offer(6, 63000, until=140), 6, "b"), "inactive"
        )
        self.assertEqual([r["total"] for r in agent.receipts()], [64000])

    def test_revocation_and_expiry(self):
        for kind in ("revoked", "expired"):
            tick = [100]
            agent = Agent(self.folder / (kind + ".db"), lambda ticks=tick: ticks[0])
            base = offer(1, 100, until=200)
            sid = propose_drop(
                agent, base, "local", approved=True, percent=20, expires=150
            )
            agent.decide(sid, base, 1, "setup", activate=True)
            if kind == "revoked":
                agent.revoke(sid)
            else:
                tick[0] = 150
            self.assertEqual(
                agent.decide(sid, offer(2, 80, until=200), 2, "cut"), "inactive"
            )
            self.assertFalse(agent.receipts())

    def replay(self):
        return json.loads(drop.convert(self.folder, START, END, 24, [0, 600, 2400]))

    def test_catalog_uses_each_enrollment(self):
        path = self.folder / "baseline.tsv"
        path.write_text(path.read_text().replace("00:00Z\t930000", "00:00Z\t900000"))
        self.assertEqual([r["ceiling"] for r in self.replay()], [706800, 684000])
        text = path.read_text()
        for alt in (
            text.replace("09:00+0900", "09:01+0900"),
            text.replace("Q1", "other"),
            text.replace("Q2", "Q1"),
            text.replace("900000", "1"),
            text.splitlines()[0],
        ):
            path.write_text(alt)
            with self.assertRaises(catalog.Invalid):
                self.replay()

    def test_pipeline_and_sanitized_rejections(self):
        args = [
            sys.executable,
            "-B",
            "-m",
            "tools.drop",
            str(self.folder),
            "--start",
            START,
            "--end",
            END,
            "--percent",
            "24",
            "--checks",
            "0",
            "600",
            "2400",
        ]
        replay = subprocess.run(args, capture_output=True, cwd=ROOT, check=True)
        raw = subprocess.run(
            ["node", "tools/replay.cjs", "--require-clean", "-"],
            input=replay.stdout,
            capture_output=True,
            cwd=ROOT,
            check=True,
        )
        metrics = json.loads(raw.stdout)
        self.assertEqual((metrics["gained"], metrics["invalidFixed"]), (1, 1))
        for extra in (["--percent", "12"], ["--unknown", "secret"]):
            bad = subprocess.run(
                args + extra, cwd=ROOT, capture_output=True, check=False
            )
            self.assertEqual(bad.returncode, 2)
            self.assertFalse(bad.stdout)
            self.assertNotIn(b"secret", bad.stderr)
            self.assertNotIn(b"private-location", bad.stderr)
