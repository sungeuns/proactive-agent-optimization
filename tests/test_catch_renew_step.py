"""Publisher state must give exactly the same evidence as the full ordered price history."""

import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_step as study
from tools import offerwatch_renew_step as step

cal = step.cal
HEAD = (cal.HEADER + "\n").encode()


def snapshot(i, pair):
    return f"A,{i},{i + 1},{pair[0]},{pair[1]}\n".encode()


class Step(unittest.TestCase):
    def test_all_price_transitions_at_six_equal_intervals(self):
        # Include a falling regular price, increase during a sale and equal last prices.
        for choices in itertools.product(
            ((110, 100), (95, 95), (100, 100), (150, 120)), repeat=5
        ):
            raw = HEAD + snapshot(1, (110, 100)) + snapshot(3, choices[0])
            old = cal.pack(raw)
            for i, pair in enumerate(choices[1:], start=2):
                row = snapshot(2 * i + 1, pair)
                raw += row
                old = step.advance(old, HEAD + row, previous_end_ms=i * 2)
                self.assertEqual(old, cal.pack(raw))

    def test_authenticated_order_is_a_host_assumption(self):
        raw = HEAD + snapshot(1, (120, 100)) + snapshot(3, (120, 100))
        first = cal.pack(raw)
        missed = snapshot(5, (120, 120))
        next_row = snapshot(7, (120, 100))
        with self.assertRaises(ValueError):
            step.advance(first, HEAD + next_row, previous_end_ms=6)
        # An erroneous host that omits a change AND supplies the older predecessor
        # can still get a well-formed packet without the true normal observation.
        wrong = step.advance(first, HEAD + next_row, previous_end_ms=4)
        good = cal.pack(raw + missed + next_row)
        self.assertEqual(cal.inspect(wrong, 2, 7)["check"], [])
        self.assertEqual(cal.inspect(good, 2, 7)["check"], ["A"])

    def test_reject_scope_clock_and_price_changes_that_break_the_contract(self):
        old = cal.pack(
            HEAD + b"A,1,2,150,90\nB,1,2,120,120\nA,3,4,150,90\nB,3,4,120,120\n"
        )
        a = b"A,5,6,150,90\n"
        b = b"B,5,6,120,100\n"
        valid = HEAD + b + a
        self.assertEqual(
            cal.inspect(step.advance(old, valid, previous_end_ms=4), 2, 5)["check"],
            ["B"],
        )
        for wrong in (
            a,
            a + a,
            a + b + a,
            a + b.replace(b"B", b"C"),
            a + b.replace(b"5", b"6"),
            a + b.replace(b"100", b"121"),
            a + b.replace(b"100", b"-1"),
            (a + b).replace(b",5,", b",4,"),
            b"\0" + a + b,
            a + b + b"\n",
        ):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                step.advance(old, HEAD + wrong, previous_end_ms=4)
        for blob in (
            b"[]",
            old + b" ",
            old.replace(b'"A"', b'"B"'),
            old.replace(b"150", b"5"),
            old.replace(b"90", b"true"),
            old.replace(b"120", b"12.5"),
            old + b"\0",
            b"x" * (cal.LIMIT + 1),
        ):
            with self.assertRaises(ValueError):
                step.advance(blob, valid, previous_end_ms=4)
        for t in (0, True, "4", 4.0, 5):
            with self.assertRaises(ValueError):
                step.advance(old, valid, previous_end_ms=t)

    def test_single_price_observation_kept_across_many_intervals(self):
        first = cal.pack(HEAD + snapshot(1, (120, 100)) + snapshot(3, (120, 120)))
        for i in range(5, 10009, 2):
            first = step.advance(
                first, HEAD + snapshot(i, (110, 100)), previous_end_ms=i - 1
            )
        self.assertEqual(json.loads(first)[2], [["A", 110, 100, 3, 4, 120]])

    def test_saved_measurement_and_mode_parity_on_tiny_panel(self):
        self.assertEqual(
            study.data.cal.digest(study.data.FILE),
            "5640810f631ed7600926cdbe150b3ecaa7fb98a941d8bf8bf1f14c972fdf27d0",
        )
        summary = study.verify(json.loads(study.data.FILE.read_bytes()))
        self.assertEqual(summary["outputs_per_pass"], 784)
        self.assertEqual(summary["passes"], 6)
        old = HEAD + snapshot(1, (120, 100)) + snapshot(3, (120, 120))
        latest = snapshot(5, (120, 100))
        frames = [(2, old, b""), (4, old + latest, HEAD + latest)]
        self.assertEqual(len({tuple(study.export(m, frames)) for m in study.NAMES}), 1)

    def test_cli_success_and_empty_stdout_on_invalid_update(self):
        raw = (study.data.cal.ROOT / "examples/renew-calendar/shift.csv").read_bytes()
        rows = raw.splitlines(keepends=True)
        prior = cal.pack(b"".join(rows[:-4]))
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "prices.json"
            path.write_bytes(prior)
            end = json.loads(prior)[1]
            for t in (end, end + 1):
                test = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "tools.offerwatch_renew_step",
                        str(path),
                        str(t),
                    ],
                    cwd=study.data.cal.ROOT,
                    input=HEAD + b"".join(rows[-4:]),
                    timeout=8,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(
                    (test.returncode, test.stdout, test.stderr),
                    (0, cal.pack(raw), b"") if t == end else (2, b"", b"hold\n"),
                )
                self.assertEqual(path.read_bytes(), prior)
