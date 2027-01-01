import json
import os
import subprocess
import unittest
from unittest.mock import patch

from optional.native_merchant import discover

START = 1893423599  # Last second of the year at UTC+09.
END = START + 3


def expected(future=True):
    rows = []
    for arm in ("A", "B"):
        for reader in ("limited", "strong"):
            hit = future and (arm == "B" or reader == "strong")
            rows.append(
                {
                    "arm": arm,
                    "reader": reader,
                    "sku": "Q",
                    "closed": True,
                    "start": START if hit else None,
                    "end": END if hit else None,
                }
            )
    return rows


class MerchantTests(unittest.TestCase):
    @patch("optional.native_merchant.subprocess.run")
    def test_invalid_interval_rejected_before_launch(self, run):
        for args in [
            (True, 100, 0),
            (1, 3),
            (0, 1, False),
            (90, 90),
            (90, 100.0),
            (100, 90),
            (100, 200, -1),
            (100, 253402268400),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                discover(*args)
        run.assert_not_called()

    @patch("optional.native_merchant.subprocess.run")
    def test_setup_clock_and_bounded_input(self, run):
        run.return_value.stdout = json.dumps(expected())
        for args, observed in [((), START - 60), ((0,), 0)]:
            self.assertEqual(discover(START, END, *args), expected())
            self.assertEqual(
                json.loads(run.call_args.kwargs["input"]),
                {"start": START, "end": END, "observed": observed},
            )

    @patch("optional.native_merchant.subprocess.run")
    def test_no_fallback_on_incomplete_invalid_or_unclosed_observations(self, run):
        for change in [
            {"closed": False},
            {"closed": 1},
            {"reader": "limited"},
            {"arm": "B"},
            {"sku": "K"},
            {"end": None},
            {"end": END + 1},
            {"extra": 0},
        ]:
            rows = expected()
            rows[1].update(change)
            run.return_value.stdout = json.dumps(rows)
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                discover(START, END)
        for output in [b"", b"invalid", b"{}", json.dumps(expected()[:3])]:
            run.return_value.stdout = output
            with self.assertRaises(RuntimeError):
                discover(START, END)
        run.side_effect = subprocess.TimeoutExpired(["node"], 30)
        with self.assertRaises(RuntimeError):
            discover(START, END)


@unittest.skipUnless(
    os.getenv("OFFERWATCH_NATIVE_BROWSER") == "1",
    "optional Playwright tests require OFFERWATCH_NATIVE_BROWSER=1",
)
class MerchantChromiumTests(unittest.TestCase):
    def test_future_setup_and_closed_tabs(self):
        self.assertEqual(discover(START, END), expected())

    def test_opening_tie_is_no_longer_a_future_hint(self):
        self.assertEqual(discover(START, END, START), expected(False))
