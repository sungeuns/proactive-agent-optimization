"""Independent checks for local, observation-number-only catalog replay."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import lantern_latch_pulse_peaks_field as study
from tools import lantern_latch_pulse_audit as a

LIMITS = (1, 2, 4, 8, 32)


def brute(prices, cap, after):
    if prices[-1] <= cap:
        for i in range(len(prices) - 1, after - 1, -1):
            if prices[i - 1] > cap >= prices[i]:
                return i + 1
    return None


def snapshot(t, **totals):
    # Give the same delivered total two components. Row order need not be stable.
    rows = ["id,mpn,price,shipping,observed_at,availability,title"]
    for sku, total in totals.items():
        rows.append(
            f"{sku},private-{sku},{total - 4} KRW,KR:::4 KRW,"
            f"2020-01-01T00:00:{t:02d}Z,in_stock,private-copy-{t}"
        )
    return ("\n".join(rows) + "\n").encode()


class Peaks(unittest.TestCase):
    def test_invalid_updates_preserve_state(self):
        stack = a.Peaks(2)
        with self.assertRaises(ValueError):
            stack.query(100, 1)
        stack.push(103, 1)
        for bad in (0, -1, True, 2.0, "2", None, 10**12):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    stack.push(bad, 2)
                with self.assertRaises(ValueError):
                    stack.query(bad, 1)
        for t in (0, 1, 3, 2.0, True):
            with self.subTest(t=t), self.assertRaises(ValueError):
                stack.push(120, t)
        self.assertEqual((stack.pairs, stack.cut), ([(103, 1)], 0))
        stack.push(100, 2)
        for anchor in (0, -1, 3, 1.0, True):
            with self.subTest(anchor=anchor), self.assertRaises(ValueError):
                stack.query(100, anchor)
        self.assertEqual(stack.query(100, 1), 2)
        self.assertIsNone(stack.query(100, 2))

    def test_short_histories_against_full_scan_and_experiment(self):
        for prices in product((98, 100, 101), repeat=6):
            for limit in LIMITS:
                live, ref = a.Peaks(limit), study.Peaks(limit)
                self.assertEqual((live.pairs, live.cut), ([], 0))
                for t, price in enumerate(prices, 1):
                    live.push(price, t)
                    ref.push(price, t)
                    self.assertLessEqual(len(live.pairs), limit)
                    self.assertEqual(live.pairs, ref.pairs)
                    self.assertEqual(live.cut, max(0, ref.cut))
                for cap, after in product(
                    (97, 98, 99, 100, 101), range(1, len(prices))
                ):
                    got = live.query(cap, after)
                    self.assertEqual(got, ref.query(cap, after))
                    if got == -1:
                        self.assertGreaterEqual(live.cut, after)
                    else:
                        self.assertEqual(got, brute(prices, cap, after))

    def test_dropped_witness_at_checkpoint_and_recovery_after_rise(self):
        for limit in LIMITS:
            stack = a.Peaks(limit)
            for t, price in enumerate(range(limit + 2, 0, -1), 1):
                stack.push(price, t)
            self.assertEqual(stack.cut, 2)
            self.assertEqual(stack.query(limit, 2), -1)
            self.assertIsNone(stack.query(limit, 3))
            if limit > 1:
                self.assertEqual(stack.query(1, 1), limit + 2)
            stack.push(200, limit + 3)
            self.assertIsNone(stack.query(100, 1))
            stack.push(100, limit + 4)
            self.assertEqual(stack.query(100, 1), -1 if limit == 1 else limit + 4)


class Audit(unittest.TestCase):
    def test_subsets_reentries_uncertainty_and_private_fields(self):
        paths = {
            "Z": [104, 102, 100, 99],
            "C": [106, 98, 104, 100],
            "B": [97, 115, 110, 99],
            "A": [104, 102, 100, 99],
            "D": [95, 96, 94, 97],
            "E": [105, 98, 97, 103],
            "private-sku": [108, 107, 106, 105],
        }
        raws = (
            snapshot(i + 1, **{k: v[i] for k, v in paths.items()}) for i in range(4)
        )
        result = a.audit(raws, dict.fromkeys("ZCBADE", 100), 1, 2)
        self.assertEqual(
            result,
            {
                "observations": 4,
                "after": 1,
                "limit": 2,
                "starts": {"B": 4, "C": 4},
                "unknown": ["A", "Z"],
                "current_only": ["A", "C", "Z"],
                "may_display": False,
                "sent": False,
            },
        )
        self.assertIs(result["may_display"], False)
        self.assertIs(result["sent"], False)

    def test_shipping_equality_and_duplicate_observations_count(self):
        raws = [
            snapshot(1, A=105, B=105),
            snapshot(2, B=101, A=101),
            snapshot(3, A=101, B=101),
            snapshot(4, A=101, B=101).replace(b"KR:::4 KRW", b"KR:::3 KRW"),
        ]
        got = a.audit(raws, {"A": 100, "B": 101}, after=2)
        self.assertEqual(got["limit"], 32)
        self.assertEqual(got["observations"], 4)
        self.assertEqual(got["starts"], {"A": 4})
        self.assertEqual(got["current_only"], ["A"])
        self.assertEqual(got["unknown"], [])

    def test_complete_catalog_and_chronology_checked_even_before_checkpoint(self):
        first = snapshot(1, A=110, B=108)
        second = snapshot(2, B=101, A=100)
        third = snapshot(3, A=98, B=99)
        for bad in (
            b"",
            b"\xff",
            second.decode(),
            snapshot(2, A=100),
            snapshot(2, A=100, B=101, C=102),
            snapshot(2, A=100, b=101),
            second.replace(b"private-B", b"private-other"),
            second.replace(b"private-A", b"private-other"),
            second.replace(b"97 KRW", b"97 USD"),
            first,
            second.replace(b"00:00:02Z", b"09:00:01+09:00"),
            snapshot(0, A=100, B=101),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as exc:
                    a.audit([first, bad, third], {"A": 100}, 2)
                self.assertNotIn("private", str(exc.exception))

    def test_invalid_requests(self):
        raws = [snapshot(1, A=101), snapshot(2, A=100)]
        caps = {"A": 100}
        for empty in ([], [raws[0]]):
            with self.assertRaises(ValueError):
                a.audit(empty, caps, 1)
        for after in (0, -1, 2, 3, True, 1.0, "1"):
            with self.subTest(after=after), self.assertRaises(ValueError):
                a.audit(raws, caps, after)
        for limit in (0, -1, 3, 33, True, 1.0, "8", None):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                a.audit(raws, caps, 1, limit)
        for invalid in ({}, {"a": 100}, {"A": 100, "X": 100}, ["A"], None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                a.audit(raws, invalid, 1)
        for cap in (0, -1, True, 100.0, "100", None, 10**12):
            with self.subTest(cap=cap), self.assertRaises(ValueError):
                a.audit(raws, {"A": cap}, 1)

    def test_cli_never_echoes_caps_or_private_metadata_on_success_or_failure(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            caps = root / "private.json"
            first = root / "private-first.csv"
            last = root / "private-last.csv"
            caps.write_bytes(b'{"A":97321}')
            first.write_bytes(snapshot(1, A=110000, private=111111))
            last.write_bytes(snapshot(2, A=92000, private=100000))
            args = [
                "changes",
                "audit",
                str(caps),
                str(first),
                str(last),
                "--after",
                "1",
            ]
            out, err = io.StringIO(), io.StringIO()
            with patch("sys.argv", args), redirect_stdout(out), redirect_stderr(err):
                a.main()
            self.assertEqual(json.loads(out.getvalue())["starts"], {"A": 2})
            self.assertEqual(err.getvalue(), "")
            self.assertNotIn("97321", out.getvalue())
            self.assertNotIn("private", out.getvalue())
            last.write_bytes(last.read_bytes().replace(b"private-A", b"other"))
            out = io.StringIO()
            with (
                patch("sys.argv", args),
                redirect_stdout(out),
                redirect_stderr(err),
                self.assertRaises(SystemExit) as failure,
            ):
                a.main()
            self.assertNotEqual(failure.exception.code, 0)
            self.assertEqual(out.getvalue(), "")
            self.assertNotIn("97321", err.getvalue())
            self.assertNotIn("private", err.getvalue())
