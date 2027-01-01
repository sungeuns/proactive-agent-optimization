"""Compare fresh offline runs, not just the published summaries."""

import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_dropwave as study
from optional import catch_renew_dropwave_kit as kit


class Wave(unittest.TestCase):
    def test_reconstruction(self):
        for h2, expected in [
            (False, [(726, 731), (916, 359), (923, 56), (924, 16), (916, 18)]),
            (True, [(920, 16), (916, 18), (924, 16)]),
        ]:
            rows = study.report(study.frozen(h2), h2)
            self.assertEqual([(x["hits"], x["carts"]) for x in rows.values()], expected)
            for x in rows.values():
                self.assertEqual(x["hits"] + x["late"], 960)

    def test_changed_records(self):
        for h2 in (False, True):
            data = study.frozen(h2)
            row = next(
                r for r in data["runs"] if r["mode"] == "keep1000" and r["case"] == 2
            )
            for path, key, value in [
                (("readers", 0), "cap", 119000),
                (("readers", 1), "status", "late"),
                (("charges", 0), "quote", 8),
                (("quotes", 0), "rev", 1234),
                (("quotes", 0), "amount", 95001),
                (("quotes", 0), "terms", "member"),
                (("quotes", 0), "end", row["until"]),
                (("readers", 0), "done", row["until"]),
                (("readers", 0), "rx", -1),
            ]:
                r = deepcopy(row)
                r[path[0]][path[1]][key] = value
                with self.assertRaises((ValueError, KeyError)):
                    study.observe(r, 0, h2)

    def test_offline_kit(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for name, raw in kit.files().items():
                (p / name).write_bytes(raw)
            r = subprocess.check_output(
                ["node", "DropWave.cjs", "demo"], cwd=p, timeout=15
            )
            statuses = [json.loads(x)["status"] for x in r.splitlines()]
            self.assertEqual(
                statuses,
                [
                    "watching",
                    "check",
                    "check",
                    "reserved",
                    "quiet",
                    "check",
                    "retired",
                    "retired",
                ],
            )
            sample = (p / "requests.csv").read_bytes()
            r = subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "Cost.py",
                    "--same-public-terms",
                    "--cart-ms",
                    "10",
                    "--valid-ms",
                    "1000",
                ],
                input=sample,
                cwd=p,
                timeout=5,
            )
            costs = json.loads(r)
            self.assertEqual(
                [costs[x]["carts"] for x in ("own", "merge", "keep100", "keep1000")],
                [6, 5, 3, 2],
            )
