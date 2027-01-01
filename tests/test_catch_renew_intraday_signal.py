import json
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_intraday_signal as app

SAMPLE = Path(__file__).resolve().parents[1] / "examples/renew-intraday/hourly.csv"
EXAMPLE = SAMPLE.read_bytes()


class Signals(unittest.TestCase):
    def test_modes(self):
        values = app.parse(EXAMPLE)
        self.assertIsNone(app.replay(values, 100000, "low", 1)["confirmed"])
        self.assertEqual(
            app.replay(values, 100000, "two", 1)["confirmed"],
            {"from": 3, "at": 4, "total_krw": 99000},
        )
        self.assertIsNone(app.replay(values, 100000, "two", 2)["confirmed"])
        self.assertEqual(
            app.replay(values, 100000, "three", 2)["confirmed"],
            {"from": 5, "at": 7, "total_krw": 100000},
        )
        self.assertEqual(app.replay(values, 100000, "low", 0)["confirmed"]["at"], 2)

    def test_future_invisible(self):
        seq = app.parse(EXAMPLE)
        for mode in app.MODES:
            for d in (0, 1, 2):
                all_rows = app.replay(seq, 100000, mode, d)["rows"]
                for i in range(1, len(seq)):
                    self.assertEqual(
                        app.replay(seq[:i], 100000, mode, d)["rows"], all_rows[:i]
                    )

    def test_start(self):
        seq = app.parse(EXAMPLE)
        for mode in app.MODES:
            expected = app.replay(seq, 100000, mode, start=5)
            self.assertEqual(expected["confirmed"]["at"], 6)
            self.assertEqual(expected["rows"][0]["hour"], 5)
            self.assertEqual(
                expected, app.replay([1] * 5 + seq[5:], 100000, mode, start=5)
            )

    def test_no_threshold_exposure(self):
        seq = app.parse(EXAMPLE)

        def exposed(limit):
            return [
                (x["signal"], x["reason"], x["floorAfter"])
                for x in app.replay(seq, limit)["rows"]
            ]

        self.assertEqual(exposed(101000), exposed(1))

    def test_gap(self):
        d = app.replay([99000, None, 100000, 100000], 100000)
        self.assertEqual(
            [r["device"] for r in d["rows"]],
            ["pending", "cancelled", "pending", "confirmed"],
        )
        self.assertFalse(d["pending"])
        day = app.replay([None] * 23 + [99999], 100000)
        self.assertTrue(day["pending"])
        self.assertIsNone(day["confirmed"])

    def test_protected_first_confirmation(self):
        # The first sufficiently long qualifying run must be found without lookahead.
        for seq in product((None, 89, 95, 96), repeat=6):
            for lag, method in enumerate(("low", "two", "three")):
                end = next(
                    (
                        i
                        for i in range(lag, 6)
                        if seq[i]
                        and seq[i] <= 95
                        and len(set(seq[i - lag : i + 1])) == 1
                    ),
                    None,
                )
                expected = (
                    None
                    if end is None
                    else {"from": end - lag, "at": end, "total_krw": seq[end]}
                )
                self.assertEqual(
                    app.replay(seq, 95, method, lag)["confirmed"], expected
                )
                self.assertEqual(app.replay(seq, 95, "all", lag)["confirmed"], expected)

    def test_input_limits(self):
        self.assertEqual(
            app.parse(EXAMPLE),
            app.parse(b"\xef\xbb\xbf" + EXAMPLE.replace(b"\n", b"\r\n")),
        )
        for raw in (
            b"",
            EXAMPLE + b"10,0",
            EXAMPLE + b"10,+1",
            EXAMPLE + b"10,01",
            EXAMPLE + b"10,1.0",
            EXAMPLE + b"10,1000000000",
            EXAMPLE.replace(b"2,", b"1,"),
            EXAMPLE.replace(b"8,", b"9,"),
            EXAMPLE * 2,
            EXAMPLE + b"\xff",
            EXAMPLE + b"10,1,2",
            EXAMPLE + b"x" * 2048,
            EXAMPLE + b"\n".join(f"{i},1".encode() for i in range(10, 25)),
        ):
            with self.assertRaises(ValueError):
                app.parse(raw)

    def test_options(self):
        for options in (
            (False, "low", 1, 0),
            (1, "one", 1, 0),
            (1, "all", -1, 0),
            (1, "two", True, 0),
            (1, "three", 2, 2),
        ):
            with self.assertRaises(ValueError):
                app.replay([1, 2], *options)
        for val in [False, 0, -1, 2.5, 10**10]:
            with self.assertRaises(ValueError):
                app.replay([val], 10)

    def test_packaged_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "signals.py").write_bytes(Path(app.__file__).read_bytes())
            cmd = [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "signals.py",
                "-",
                "--limit",
                "100000",
            ]
            ok = json.loads(subprocess.check_output(cmd, cwd=folder, input=EXAMPLE))
            self.assertEqual(
                (ok["signals"], ok["confirmed"]["at"], ok["sent"], ok["orders"]),
                (3, 4, 0, 0),
            )
            bad = subprocess.run(
                cmd, cwd=folder, input=b"bad", capture_output=True, check=False
            )
            self.assertEqual(
                (bad.returncode, bad.stdout, json.loads(bad.stderr)["status"]),
                (2, b"", "hold"),
            )
