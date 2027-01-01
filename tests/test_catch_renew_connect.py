"""End-to-end invariants for the measured feed experiment and its downloadable client."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_connect as study
from optional import catch_renew_connect_kit as kit
from optional import catch_renew_connect_live as live


class FeedTiming(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(study.FINAL.read_bytes())

    def test_two_runs_and_controls(self):
        runs = study.check()
        for by in (runs["wallClock"], runs["beforeRaceFix"]["wallClock"]):
            self.assertEqual(
                sorted(by[f"plain-{i}"]["blocks"][0] for i in range(10)),
                list(range(10)),
            )
            for key in ("dated", "json", "tsv", "fast"):
                self.assertEqual(
                    by[key]["actions"], {"show": 10, "hold": 30, "skip": 10}
                )
                self.assertEqual(
                    by[key]["bundlesAfterInitial"], 100 if key == "fast" else 10
                )

    def test_no_leakage_and_equal_conversion(self):
        base = self.doc["base"]
        expected = [base + i * 10 + t for i, t in enumerate(live.OFFSETS)]
        for t in [base - 1, *expected]:
            normal = [
                live.read(fmt, live.export(fmt, base, t))
                for fmt in ("dated", "tsv", "json")
            ]
            self.assertEqual(len(set(normal)), 1)
            plain = live.read("plain-0", live.export("plain-0", base, t))
            self.assertEqual(plain, live.read("fast", live.export("fast", base, t)))
            plain_feed = live.agent.source.feed(plain)
            for k, v in live.agent.source.feed(normal[0]).items():
                if v[2] and v[2] > t:
                    self.assertIsNone(plain_feed[k][2])
                    self.assertIsNone(plain_feed[k][1])
                else:
                    self.assertEqual(plain_feed[k], v)

    def test_period_slippage_and_long_sales(self):
        grid = study.sensitivity()
        self.assertEqual(grid["opportunitiesPerMethod"], 14350)
        rows = {tuple(r[:4]): r[4:] for r in grid["perAllPhases"]}
        self.assertEqual(rows[10, 1, 0, 350], [1, 10, 10])
        self.assertEqual(rows[10, 10, 0, 350], [10, 10, 10])
        self.assertEqual(rows[10, 1, -1, 350], [1, 0, 10])
        self.assertEqual(rows[10, 1, 1, 350], [1, 0, 0])
        self.assertEqual(rows[10, 1, 0, 1100], [0, 0, 0])
        for (period, duration, offset, lag), r in rows.items():
            self.assertEqual(r[0], max(0, min(period, duration - lag // 1000)))
            self.assertEqual(r[1], period * int(0 <= offset < duration - lag // 1000))
            self.assertGreaterEqual(r[2], r[1])

    def test_mutated_screens(self):
        for field, value in (
            ("text", "wrong"),
            ("first", 0),
            ("end", 10**17),
            ("count", 0),
            ("largest", 200),
            ("nodes", 2),
        ):
            with self.subTest(field=field):
                frame = self.doc["readers"]["plain-0"]["calls"][4]["frame"]
                old = frame[field]
                frame[field] = value
                with self.assertRaises(ValueError):
                    study.aggregate(self.doc)
                frame[field] = old

    def test_tampered_cost_and_consent(self):
        call = self.doc["readers"]["plain-0"]["calls"][4]
        for field, value in (
            ("cart", {}),
            ("decisions", [["P40", "show", "skip"]]),
            ("bytes", 20),
            ("seen", 0),
        ):
            old = call[field]
            call[field] = value
            with self.assertRaises(ValueError):
                study.aggregate(self.doc)
            call[field] = old

    def test_dropped_poll(self):
        del self.doc["readers"]["fast"]["calls"][0]
        with self.assertRaises(ValueError):
            study.aggregate(self.doc)


class ConnectDownload(unittest.TestCase):
    def test_download(self):
        raw = kit.check()
        self.assertLess(len(raw), 35000)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(sorted(z.namelist()), sorted(kit.files()))
            self.assertIsNone(z.testzip())
            for p, v in kit.files().items():
                self.assertEqual(v, z.read(p))

    def test_pair_to_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            package = p / kit.OUT.name
            package.write_bytes(kit.check())
            for k, v in kit.files().items():
                if k.startswith("examples/"):
                    (p / Path(k).name).write_bytes(v)

            def run(*args, code=0):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", package, *args],
                    cwd=d,
                    check=False,
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(r.returncode, code, r.stderr)
                return r.stdout

            args = ("woo-kr", "native-seoul.csv", "--shipping", "0")
            tsv = run(*args, "--google", "native-seoul.json")
            self.assertEqual(tsv, run(*args))
            self.assertEqual(len(live.agent.source.feed(tsv)), 10)
            self.assertEqual(run(*args, "--google", "products.tsv", code=2), b"")
            self.assertEqual(
                json.loads(run("inspect", "native-seoul.json"))["scheduled"], 10
            )
            self.assertEqual(json.loads(run("inspect", "products.tsv"))["usable"], 3)


if __name__ == "__main__":
    unittest.main()
