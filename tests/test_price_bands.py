"""Inverse price bands must agree with direct totals for every tested product price."""

import json
import subprocess
import sys
import unittest
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import price_bands as lib

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = json.loads((ROOT / "examples/mail/bands.json").read_bytes())
BASE = SAMPLE["rules"]


class Bands(unittest.TestCase):
    def test_public_feed_coverage(self):
        for base in (95000, 105000, 110000, 110001, 115000, 120000, 150000):
            for bps in (1, 100, 434, 435, 500, 1500, 2000, 9999):
                public = lib.public_feed(BASE, base, bps)
                for price in (
                    10001,
                    94999,
                    95000,
                    95001,
                    99999,
                    100000,
                    109250,
                    109251,
                    110000,
                    110001,
                ):
                    self.assertEqual(
                        any(
                            lo <= price <= hi
                            for lo, hi in public["uncovered_candidate_bands"]
                        ),
                        price - 10000 + (0 if price >= 100000 else 15000) <= 100000
                        and price * 10000 > base * (10000 - bps),
                    )
                self.assertEqual(
                    public["covers_all_candidate_prices"],
                    110000 * 10000 <= base * (10000 - bps),
                )
                allowed = [
                    d for d in range(1, 10000) if 110000 * 10000 <= base * (10000 - d)
                ]
                self.assertEqual(
                    public["largest_covering_drop_bps"], max(allowed, default=None)
                )
        self.assertIsNone(
            lib.public_feed(BASE | {"cap": 0}, 115000, 500)[
                "covers_all_candidate_prices"
            ]
        )
        for a, b in ((True, 1), (110000, False), (0, 1), (100000, 10000)):
            with self.assertRaises(ValueError):
                lib.public_feed(BASE, a, b)
        out = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tools.price_bands",
                    "examples/mail/bands.json",
                    "--public-feed",
                    "115000",
                    "500",
                ],
                cwd=ROOT,
            )
        )
        self.assertEqual(
            out["public_feed"]["uncovered_candidate_bands"], [[109251, 110000]]
        )

    def test_coupon_cliff(self):
        result = lib.inspect(SAMPLE)
        self.assertEqual(result["candidate_bands"], [[10001, 95000], [100000, 110000]])
        self.assertEqual(result["extra_below_upper"], [[95001, 99999]])
        self.assertEqual(
            result["steps"],
            ["wait", "wait", "quote", "quote", "wait", "quote", "unknown"],
        )
        self.assertFalse(result["exact_single_threshold"])
        self.assertEqual(
            lib.solve(BASE | {"before_coupon": False})["candidate_bands"],
            [[10001, 95000], [110000, 110000]],
        )
        self.assertEqual(
            lib.solve(BASE | {"before_coupon": False, "choice": "either"})[
                "candidate_bands"
            ],
            [[10001, 95000], [100000, 100000], [110000, 110000]],
        )

    def test_exhaustive_small_money(self):
        scenarios = product(
            [{"fixed": 3}, {"bps": 1}, {"bps": 1000}, {"bps": 3333}, {"bps": 9999}],
            [True, False],
            ["either", "never", "required"],
            [0, 1, 7, 43],
            [0, 8, 15, 46],
            range(0, 42, 3),
        )
        count = 0
        for c, before, choice, fee, threshold, limit in scenarios:
            first = c.get("fixed", 0) + 1
            plan = lib.solve(
                {
                    "first": first,
                    "last": 44,
                    "coupon": c,
                    "choice": choice,
                    "minimum": threshold,
                    "fee": fee,
                    "cap": limit,
                    "before_coupon": before,
                }
            )
            candidates = set()
            for k, ranges in plan["by_choice"].items():
                actual = {x for lo, hi in ranges for x in range(lo, hi + 1)}
                expected = set()
                for p in range(first, 45):
                    discount = (
                        c.get("fixed", p * c.get("bps", 0) // 10000)
                        if k == "coupon"
                        else 0
                    )
                    net = p - discount
                    if (
                        net + (fee if (p if before else net) < threshold else 0)
                        <= limit
                    ):
                        expected.add(p)
                    count += 1
                self.assertEqual(actual, expected)
                candidates.update(expected)
            self.assertEqual(
                {x for lo, hi in plan["candidate_bands"] for x in range(lo, hi + 1)},
                candidates,
            )
            self.assertEqual(plan["inclusive_upper"], max(candidates, default=None))
            extras = set(range(first, max(candidates, default=0) + 1)) - candidates
            self.assertEqual(
                {x for lo, hi in plan["extra_below_upper"] for x in range(lo, hi + 1)},
                extras,
            )
            self.assertEqual(
                plan["exact_single_threshold"], bool(candidates) and not extras
            )
        self.assertEqual(count, 388864)

    def test_large_and_out_of_scope(self):
        edge = BASE | {
            "first": 1,
            "last": lib.MAX,
            "coupon": {"bps": 9999},
            "cap": 100000,
            "fee": 0,
        }
        self.assertEqual(lib.solve(edge)["candidate_bands"], [[1, lib.MAX]])
        self.assertEqual(lib.solve(BASE | {"cap": 0})["candidate_bands"], [])
        for change in (
            {"first": 10000},
            {"cap": False},
            {"fee": -1},
            {"last": lib.MAX + 1},
            {"coupon": {"fixed": 0}},
            {"coupon": {"bps": 10000}},
            {"coupon": {"bps": 1, "fixed": 1}},
            {"coupon": []},
            {"choice": "other"},
            {"before_coupon": 1},
            {"secret": "no"},
        ):
            with self.assertRaises(ValueError):
                lib.solve(BASE | change)
        for prices in ([True], [0], None, [1] * 10001):
            with self.assertRaises(ValueError):
                lib.inspect(SAMPLE | {"prices": prices})

    def test_bad_inputs_do_not_echo_file_contents(self):
        with TemporaryDirectory() as tmp:
            f = Path(tmp) / "bad.json"
            for raw in (
                b'{"name":"private-example","name":5}',
                b"x" * 131073,
                b'{"rules":NaN,"prices":[]}',
            ):
                f.write_bytes(raw)
                r = subprocess.run(
                    [sys.executable, "-B", "-m", "tools.price_bands", str(f)],
                    cwd=ROOT,
                    check=False,
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual(r.returncode, 2)
                self.assertFalse(r.stdout)
                self.assertNotIn(b"private-example", r.stderr)
