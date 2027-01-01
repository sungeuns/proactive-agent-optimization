"""Recompute thresholds, timing, and archive checks from the stored lab run."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_watchlist as m
from optional import catch_renew_watchlist_kit as kit


class Measurements(unittest.TestCase):
    def test_locked(self):
        obj = m.check()
        for lane, count, reads in [
            ("fixed", 1, 24),
            ("preview", 12, 24),
            ("fast", 12, 90),
        ]:
            self.assertEqual(obj["summary"][lane]["displayed"], count)
            self.assertEqual(obj["summary"][lane]["reads"], reads)
            self.assertEqual(obj["summary"][lane]["afterEndSamples"], 0)
        self.assertEqual(
            [k for k, v in obj["controls"].items() if v["success"]], ["lower"]
        )

    def test_gap_and_late(self):
        frames = [[n, "exact"] for n in [0, 90, 180, 310, 400, 490, 510]]
        self.assertEqual(m.continuous(frames, 1, "exact", 0, 500), ([0, 180], 1))
        frames[2][1] = "wrong"
        with self.assertRaises(ValueError):
            m.continuous(frames, 1, "exact", 0, 500)

    def test_evidence_tamper(self):
        for key in ("price", "start", "pixel", "probe"):
            r = m.original(0)["records"][0]
            if key == "price":
                r["agents"]["preview"]["http"][-1][-1][0][3] += 1
            elif key == "start":
                r["start"] += 1
            elif key == "pixel":
                r["frames"][36][2] = "wrong"
            else:
                r["probe"][-1] += 1
            with self.assertRaises(ValueError):
                m.audit(r, "preview", 2)

    def test_kit_demo(self):
        raw = kit.check()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 7)
            self.assertEqual(z.read(kit.SHOP), kit.seller())
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / kit.OUT.name
            p.write_bytes(raw)
            r = subprocess.run(
                [sys.executable, "-I", "-B", "-S", str(p), "demo"],
                cwd=d,
                check=True,
                capture_output=True,
                timeout=10,
            )
            rows = [json.loads(s) for s in r.stdout.splitlines()]
            self.assertEqual(
                [r["total_krw"] for r in rows if r["status"] == "candidate"], [100000]
            )
            self.assertEqual(list(Path(d).iterdir()), [p])
