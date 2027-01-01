"""Run the packaged planner through the interface available to a host."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from optional import catch_window_page as page

w, trial = page.w, page.trial


class DeliveredKit(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / page.ARCHIVE
        self.path.write_bytes(page.package())
        self.argv = [sys.executable, "-I", "-B", str(self.path)]
        with zipfile.ZipFile(self.path) as z:
            self.docs = {n: z.read(n) for n in z.namelist()}

    def cmd(self, *args, data=b"", ok=0):
        raw = data if type(data) is bytes else w.encode(data).encode()
        out = subprocess.run(
            self.argv + list(args),
            cwd=self.folder,
            capture_output=True,
            input=raw,
            check=False,
            timeout=10,
        )
        self.assertEqual(out.returncode, ok, out.stderr)
        self.assertFalse(out.stderr)
        return out.stdout

    def act(self, *args, **kwargs):
        return json.loads(self.cmd(*args, **kwargs))

    def test_archive(self):
        self.assertEqual(page.render(self.path.read_bytes()), page.PAGE.read_bytes())
        self.assertEqual(self.docs["START.ko.md"], page.GUIDE.read_bytes())
        self.assertEqual(
            self.docs[page.live.lab.HELPER.name], page.live.lab.HELPER.read_bytes()
        )
        self.assertEqual(
            self.cmd("html", data=self.docs["windows.json"]), self.docs["windows.html"]
        )
        self.assertEqual(
            self.act("demo")["planned_checks"],
            [
                {"offset_s": 16, "skus": ["WX-1", "WX-2", "WX-3"]},
                {"offset_s": 40, "skus": ["WX-4", "WX-5", "WX-6"]},
            ],
        )
        self.assertEqual(
            self.act("preview", data=self.docs["review.json"])["covered"], 6
        )
        self.assertEqual(
            self.act("forecast", data=self.docs["forecast.json"])["total_scenarios"], 18
        )
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_explicit_authorization(self):
        sample = self.act("example")
        self.assertFalse(sample["policy"]["consent"])
        self.assertEqual(
            self.act("start", "watch.db", data=sample, ok=2)["status"], "hold"
        )
        self.assertFalse((self.folder / "watch.db").exists())
        self.assertEqual(self.act("preview", data=sample)["covered"], 6)
        sample["policy"]["consent"] = True
        self.assertEqual(self.act("start", "watch.db", data=sample)["left"], 2)
        self.assertEqual(self.act("take", "watch.db")["status"], "planned")
        self.assertEqual(
            self.act("start", "watch.db", data=sample, ok=2)["status"], "hold"
        )
        self.assertEqual(self.act("replace", "watch.db", data=[])["status"], "empty")
        self.assertEqual(self.act("wait", "watch.db")["status"], "empty")
        self.assertEqual(self.act("cancel", "watch.db")["status"], "cancelled")
        self.assertEqual(self.act("next", "watch.db")["status"], "cancelled")
        self.assertEqual(os.stat(self.folder / "watch.db").st_mode & 0o777, 0o600)

    def test_real_foreground_wait(self):
        start = round(time.time() * 1000) + 900
        doc = page.cli.samples(start)
        doc["policy"].update(
            visits=1, consent=True, slots_ms=[start], grace_ms=3000, reserve_ms=3000
        )
        self.assertEqual(self.act("start", "one.db", data=doc)["status"], "planned")
        selected = self.act("wait", "one.db")
        self.assertGreaterEqual(time.time_ns() // 1000000, start)
        self.assertEqual(selected["status"], "check")
        self.assertEqual(selected["skus"], ["WX-1"])
        ticket = {"ticket": selected["ticket"]}
        self.assertEqual(self.act("guard", "one.db", data=ticket)["status"], "current")
        self.assertEqual(self.act("wait", "one.db")["status"], "spent")
        self.act("cancel", "one.db")
        self.assertEqual(
            self.act("guard", "one.db", data=ticket)["status"], "cancelled"
        )

    def test_reject_bad_schedules(self):
        for raw in (
            b"null",
            b"{}",
            b" " * 131073,
            b'[{"sku":"a","start_ms":1,"start_ms":2,"end_ms":9}]',
            b'[{"sku":"<a>","start_ms":1,"end_ms":9}]',
        ):
            self.assertEqual(self.act("html", data=raw, ok=2), {"status": "hold"})


class OfflineEvidence(unittest.TestCase):
    def test_comparison(self):
        ms = trial.masks(trial.GROUPS, range(8))
        self.assertEqual(
            [trial.covered(ms, trial.choose(k, ms, 2)) for k in trial.MODES],
            [4, 5, 6, 6],
        )
        self.assertEqual(
            [trial.covered(ms, trial.regular(8, 2, i)) for i in range(4)], [3, 4, 4, 5]
        )
        self.assertEqual(w.points(ms, 1), (3,))
        self.assertEqual(w.points(ms, 2), (2, 5))
        self.assertEqual(w.points(ms, 8), (2, 5))

    def test_closed_format(self):
        rows = page.cli.samples(1800000000000)["rows"]
        html = w.visible(rows)
        self.assertEqual(w.from_html(html.encode()), rows)
        for altered in (
            html.replace("Z", "", 1),
            html.replace("WX-1", "WX-2"),
            html + "<script></script>",
            html.replace("<code>", "<i>"),
            html.replace("00.000Z", "00.001Z", 1)
            if "00.000Z" in html
            else html.replace(".000Z", ".001Z", 1),
        ):
            with self.assertRaises(ValueError):
                w.from_html(altered.encode())

    def test_complete_search(self):
        data = trial.verify(json.loads(trial.FILE.read_bytes()))
        self.assertEqual(json.loads(w.encode(trial.exhaustive())), data["mini"])
        self.assertEqual(data["mini"]["totals"]["biggest"]["ties"], 82251)
        self.assertEqual(data["mini"]["totals"]["best_phase"]["ties"], 60656)

    def test_simulated_budgets(self):
        data = json.loads(trial.FILE.read_bytes())
        for table in data["sim"].values():
            for scene, plans in table.items():
                for k, cell in plans.items():
                    self.assertEqual(cell["regular"]["visits"], int(k) * 240)
                    if scene == "current":
                        self.assertEqual(cell["oracle"]["hit"], cell["exact"]["hit"])
        modes = data["sim"]["cluster"]["current"]["2"]
        self.assertEqual(modes["exact"]["hit"], 4087)
        self.assertEqual(modes["regular"]["hit"], 1504)
