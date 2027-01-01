"""Local preflight only. No display, notification daemon or field ledger needed."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from pilot.display_cli import MAX_BYTES, compare

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "pilot/sample-display.json"
BLANK = [[-1, "blank"], [0, "blank"]]


def study(a, b, gap=100, **changes):
    mission = {
        "id": "P998877",
        "start": 0,
        "end": 100,
        "eligible": True,
        "revoked": None,
    }
    mission.update(changes)
    rows = [
        dict(mission, arm=arm, samples=trace)
        for arm, trace in (("A", a), ("B", b))
        if trace is not None
    ]
    return {"max_gap": gap, "plan": [mission], "observations": rows}


def score(*args, **kwargs):
    return compare(json.dumps(study(*args, **kwargs)).encode())


def cli(path="-", raw=b""):
    return subprocess.run(
        [sys.executable, "-B", "-m", "pilot.display_cli", path],
        cwd=ROOT,
        input=raw,
        capture_output=True,
        check=False,
        timeout=10,
    )


class DisplayCliTests(unittest.TestCase):
    def test_example_and_private_output(self):
        file = cli(str(SAMPLE))
        self.assertEqual(file.returncode, 0, file.stderr)
        self.assertEqual(cli(raw=SAMPLE.read_bytes()).stdout, file.stdout)
        self.assertNotIn(b"P001", file.stdout)
        report = json.loads(file.stdout)
        self.assertEqual(report["B_minus_A_bounds_pp"], [-33.333, 66.667])
        self.assertEqual(
            report["eligible_single_timely"], {"B_only": 1, "unresolved": 2}
        )
        self.assertEqual(report["arms"]["A"]["controls"], {"sampled_blank": 1})
        right = report["arms"]["B"]
        self.assertEqual(right["controls"], {"alert_sampled": 1})
        self.assertEqual(right["missing"], 1)
        self.assertEqual(right["timely_still_visible_at_or_after_end"], 1)
        self.assertEqual(right["flags"]["visible_at_or_after_revocation"], 1)

    def test_absent_pairs_and_partial_observation(self):
        report = score(None, None)
        self.assertEqual(report["both_missing"], 1)
        self.assertEqual(report["B_minus_A_bounds_pp"], [-100, 100])
        hit = BLANK + [[10, "exact"], [100, "blank"]]
        for b in (None, [], hit[:-1], hit + [[101, "unknown"]], hit + [[201, "blank"]]):
            report = score(hit, b)
            self.assertEqual(report["B_minus_A_bounds_pp"], [-100, 0])
            self.assertEqual(report["arms"]["B"]["incomplete"], int(b is not None))
        self.assertEqual(score(hit, hit)["eligible_single_timely"], {"both": 1})

    def test_violations_survive_incomplete_coverage(self):
        a = BLANK + [[1, "exact"], [3, "blank"], [9, "wrong"]]
        b = BLANK + [[1, "exact"], [2, "unknown"]]
        report = score(a, b)
        self.assertEqual(report["B_minus_A_bounds_pp"], [0, 100])
        for flag in ("duplicate", "incorrect", "missing_end"):
            self.assertEqual(report["arms"]["A"]["flags"][flag], 1)

    def test_cutoffs_and_persistence(self):
        start = BLANK + [[899999, "blank"]]
        a = start + [[900000, "exact"], [900010, "blank"]]
        b = start + [[900000, "blank"], [900001, "exact"], [900010, "blank"]]
        report = score(a, b, gap=900000, end=900010)
        self.assertEqual(report["B_minus_A_bounds_pp"], [-100, 0])
        a = BLANK + [[49, "exact"], [50, "exact"], [100, "exact"]]
        b = BLANK + [[49, "blank"], [50, "exact"], [100, "blank"]]
        report = score(a, b, revoked=50)
        self.assertEqual(report["B_minus_A_bounds_pp"], [-100, 0])
        for key in ("end", "revocation"):
            metric = "timely_still_visible_at_or_after_" + key
            self.assertEqual(report["arms"]["A"][metric], 1)
            self.assertEqual(report["arms"]["B"][metric], 0)
        control = score(a, None, revoked=0)
        self.assertIsNone(control["B_minus_A_bounds_pp"])
        self.assertIsNone(control["arms"]["A"]["single_timely"]["bounds_pct"])
        self.assertEqual(control["arms"]["B"]["controls"], {"missing": 1})
        self.assertEqual(control["arms"]["A"]["flags"]["unauthorized"], 1)

    def test_strict_schema_and_mission(self):
        for patch in (
            {"id": "P2"},
            {"arm": "C"},
            {"arm": "A"},
            {"eligible": 1},
            {"eligible": False},
            {"revoked": 100},
            {"start": False},
            {"start": -1},
            {"end": 101},
            {"extra": 1},
            {"samples": {}},
            {"samples": [[1, "bad"]]},
            {"samples": [[False, "exact"]]},
            {"samples": [[0, "blank"]] * 2},
        ):
            data = study([], [])
            data["observations"][1].update(patch)
            with self.assertRaises(ValueError):
                compare(json.dumps(data).encode())
        data = study(None, None)
        for patch in (
            {"plan": []},
            {"plan": data["plan"] * 2},
            {"max_gap": True},
            {"max_gap": 0},
            {"note": "private"},
            {"observations": None},
        ):
            with self.assertRaises(ValueError):
                compare(json.dumps(data | patch).encode())
        for patch in (
            {"id": "user"},
            {"start": 100},
            {"eligible": 1},
            {"revoked": True},
        ):
            with self.assertRaises(ValueError):
                score(None, None, **patch)

    def test_json_limits_and_redaction(self):
        raw = json.dumps(study([], [])).encode()
        for x in (b"NaN", b"1.0", b"1e1", b"9007199254740992", b'1, "max_gap": 10'):
            with self.assertRaises(ValueError):
                compare(raw.replace(b'"max_gap": 100', b'"max_gap": ' + x))
        with self.assertRaises(ValueError):
            compare(raw + b" " * MAX_BYTES)
        valid = cli(raw=raw)
        self.assertEqual(valid.returncode, 0)
        self.assertNotIn(b"998877", valid.stdout)
        for contents in (raw.replace(b"[]", b'[[1234567, "secret"]]'), b"secret\xff"):
            bad = cli(raw=contents)
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(bad.stdout, b"")
            for text in (b"secret", b"998877", b"1234567", b"Traceback"):
                self.assertNotIn(text, bad.stderr)
