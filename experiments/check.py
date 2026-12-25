import sys
import unittest
from datetime import timedelta
from pathlib import Path

from prices import Reader, run

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pilot"))
from store import render, utc


class StoreTests(unittest.TestCase):
    def test_controlled_prices(self):
        rows = run()
        self.assertEqual(len(rows), 48)
        for arm, expected in [
            ("A-first", [5, 2, 2]),
            ("A-selector", [12, 0, 0]),
            ("B-current", [12, 0, 0]),
            ("B-conflict", [0, 6, 6]),
        ]:
            self.assertEqual(
                [
                    sum(r[key] for r in rows if r["arm"] == arm)
                    for key in ["exact", "fp", "fn"]
                ],
                expected,
            )

    def test_same_ground_truth_and_visibility(self):
        t = utc("2030-01-01T12:00:00+09:00")
        for offset in [-1, 0, 2, 3, 44, 45, 48, 60]:
            for delay in [0, 3]:
                for cancelled in [True, False]:
                    expected = (
                        700000
                        if not cancelled and delay <= offset < delay + 45
                        else 1000000
                    )
                    for arm in "ABC":
                        html = render(
                            arm, t + timedelta(minutes=offset), t, delay, 45, cancelled
                        )
                        self.assertEqual(
                            t.isoformat() in html, arm == "C" and not cancelled
                        )
                        self.assertIn("noindex", html)
                        reader = Reader()
                        reader.feed(html)
                        self.assertEqual(reader.read("selector"), expected)
                        self.assertEqual(
                            reader.read("schema"), None if arm == "A" else expected
                        )

    def test_timezone(self):
        self.assertEqual(utc("2030-01-01T12:00:00+09:00"), utc("2030-01-01T03:00:00Z"))
        with self.assertRaises(ValueError):
            utc("2030-01-01T12:00:00")


if __name__ == "__main__":
    unittest.main()
