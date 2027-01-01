import json
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_revisit as d7


def record(screen="shown", events=(), through=d7.END):
    return {
        "optIn": True,
        "screen": screen,
        "events": [list(x) for x in events],
        "observedSeconds": through,
    }


class TestRevisit(unittest.TestCase):
    def test_d7_is_an_interval_and_one_vote_per_assigned_person(self):
        for offset in (0, 1, d7.D7 - 1, d7.D7, d7.D7 + 1, d7.END - 1):
            for action in d7.ACTIONS:
                event = [offset, action]
                x = d7.classify(record(events=[event, event]))
                expected = int(
                    offset >= d7.D7 and action in ("manual_check", "manual_watch")
                )
                self.assertEqual(
                    (x["manual"], x["confirmedNo"]), (expected, 1 - expected)
                )
                self.assertEqual(x["anyAction"], int(offset >= d7.D7))
        with self.assertRaises(ValueError):
            d7.classify(record(events=[[d7.END, "manual_check"]]))

    def test_example_has_equal_activity_and_inconclusive_reuse(self):
        report = d7.audit(d7.example())
        a, b = report["A"], report["B"]
        self.assertEqual(a["anyAction"], 6)
        self.assertEqual(b["anyAction"], 6)
        self.assertEqual(a["reuse"], {"n": 8, "low": 2, "high": 5})
        self.assertEqual(b["reuse"], {"n": 8, "low": 4, "high": 5})
        self.assertEqual(a["shownAndReuse"], {"n": 8, "low": 1, "high": 4})
        self.assertEqual(b["shownAndReuse"], {"n": 8, "low": 3, "high": 4})
        self.assertEqual(a["byScreen"]["miss"]["reuse"], {"n": 2, "low": 0, "high": 1})
        self.assertEqual(
            a["byScreen"]["unknown"]["reuse"], {"n": 1, "low": 1, "high": 1}
        )
        self.assertEqual((a["withdrawn"], a["missing"], a["censored"]), (1, 1, 1))
        self.assertEqual(b["censored"], 1)
        for bounds in report["BminusA"].values():
            self.assertEqual(bounds, {"denominator": 64, "low": -8, "high": 24})

    def test_all_three_assignment_completions(self):
        # Each hidden outcome is a pair (timely display, voluntary reuse).
        unknown = [(0, 0), (0, 1), (1, 0), (1, 1)]
        cases = [(None, unknown), ("withdrawn", unknown)]
        for screen, possible in (
            ("shown", [1]),
            ("miss", [0]),
            ("unknown", [0, 1]),
            ("invalid", [0]),
        ):
            for use, outcomes in ((None, [0, 1]), (0, [0]), (1, [1])):
                events = [(d7.D7, "manual_check")] if use else []
                row = record(screen, events, d7.END if use == 0 else d7.D7 + 1)
                cases.append((row, list(product(possible, outcomes))))
        for selected in product(cases, repeat=3):
            entries, outcomes = zip(*selected, strict=True)
            arm = d7.arm(
                {
                    "assigned": 3,
                    "withdrawn": entries.count("withdrawn"),
                    "rows": [x for x in entries if isinstance(x, dict)],
                }
            )
            completions = list(product(*outcomes))
            reused = [sum(r for _, r in row) for row in completions]
            both = [sum(s * r for s, r in row) for row in completions]
            for key, counts in (("reuse", reused), ("shownAndReuse", both)):
                self.assertEqual(
                    arm[key], {"n": 3, "low": min(counts), "high": max(counts)}
                )

    def test_difference_handles_unequal_or_empty_arms(self):
        intervals = [
            d7.bounds(n, x, y)
            for n in range(1, 5)
            for x in range(n + 1)
            for y in range(x, n + 1)
        ]
        for a, b in product(intervals, repeat=2):
            gap = d7.difference(a, b)
            possible = [
                Fraction(y, b["n"]) - Fraction(x, a["n"])
                for x in range(a["low"], a["high"] + 1)
                for y in range(b["low"], b["high"] + 1)
            ]
            self.assertEqual(Fraction(gap["low"], gap["denominator"]), min(possible))
            self.assertEqual(Fraction(gap["high"], gap["denominator"]), max(possible))
        empty = {"assigned": 0, "withdrawn": 0, "rows": []}
        report = d7.audit(d7.example() | {"A": empty})
        self.assertEqual(report["BminusA"], {"reuse": None, "shownAndReuse": None})

    def test_consent_identity_and_chronology(self):
        for edit in [
            {"optIn": False},
            {"optIn": 1},
            {"id": "x"},
            {"screen": "sent"},
            {"screen": "accepted"},
            {"screen": {}},
            {"observedSeconds": False},
            {"observedSeconds": d7.END + 1},
            {"events": [[1, "manual_check"]], "observedSeconds": 1},
            {"events": [[4, "manual_check"], [2, "refresh"]]},
            {"events": [[True, "manual_check"]]},
            {"events": [[2, "login"]]},
            {"events": [[2, "manual_check", "identity"]]},
            {"events": [[1, "refresh"]] * 4097},
        ]:
            with self.assertRaises(ValueError):
                d7.classify(record() | edit)
        original = d7.example()
        for edit in [
            {"assigned": False},
            {"withdrawn": -1},
            {"withdrawn": 3},
            {"assigned": 5},
            {"userId": "x"},
            {"rows": None},
        ]:
            with self.assertRaises(ValueError):
                d7.audit(original | {"A": original["A"] | edit})

    def test_isolated_cli_valid_and_bad_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "try.py"
            path.write_bytes(Path(d7.__file__).read_bytes())

            def run(*opts, data=b""):
                return subprocess.run(
                    [sys.executable, "-B", "-I", "-S", str(path), *opts],
                    cwd=tmp,
                    input=data,
                    capture_output=True,
                    check=False,
                    timeout=10,
                )

            sample = run("--example").stdout
            self.assertEqual(json.loads(sample), d7.example())
            output = run("--stdin", data=sample)
            self.assertEqual(output.returncode, 0)
            self.assertEqual(output.stdout, run().stdout)
            self.assertNotIn(b"events", output.stdout)
            for raw in [
                sample.replace(b'"optIn": true', b'"optIn":false,"optIn":true', 1),
                b'{"name":"never-echo"}',
                b" " * (d7.MAX_BYTES + 1),
                b"\xff",
            ]:
                out = run("--stdin", data=raw)
                self.assertTrue(out.returncode)
                self.assertEqual(out.stdout, b"")
                self.assertNotIn(b"never-echo", out.stderr)
                self.assertNotIn(b"Traceback", out.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [path])
