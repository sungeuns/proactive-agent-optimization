"""Synthetic threshold and timing checks plus fixed anonymous replay."""

import json
import random
import shutil
import subprocess
import unittest
from collections import Counter
from itertools import product
from pathlib import Path

from optional import pricewindow_history as p


class PriceHistory(unittest.TestCase):
    def test_repeat_registration_does_not_peek(self):
        self.assertEqual(p.registration(1), -1)
        self.assertEqual(p.registration(0b11001), 3)
        for d in range(14):
            self.assertEqual(
                p.registration(0b11001 | (1 << (14 + d))), -2 if d <= 3 else 3
            )

    def test_every_short_history_contains_all_possible_strict_targets(self):
        for sequence in product((0, 90, 94, 95, 100), repeat=6):
            t = 5
            current = sequence[t]
            labels = p.mark(sequence, t)
            needed = any(
                current and current < registered for registered in sequence[:-1]
            )
            five = any(
                current and 100 * current <= 95 * registered
                for registered in sequence[:-1]
            )
            self.assertEqual("high7" in labels, needed)
            self.assertEqual("five7" in labels, five)
        values = [100] + [0] * 6 + [80, 80] + [0] * 4 + [81, 99, 99]
        self.assertIn("high7", p.mark(values, 7))
        self.assertNotIn("high7", p.mark(values, 8))
        self.assertIn("high14", p.mark(values, 14))
        self.assertNotIn("high14", p.mark(values, 15))
        self.assertIn("rise", p.mark(values, 14))

    def test_masks_against_registration_by_registration(self):
        generator = random.Random(3519)
        for _ in range(12):
            series = [
                generator.choice([0, 77, 87, 91, 92, 95, 101, 115]) for _ in range(28)
            ]
            registrations = {i: i % 3 + 1 for i in range(1, 14) if series[i]}
            bits = Counter()
            for t in range(28):
                for name in p.mark(series, t):
                    bits[name] |= 1 << t
            rows = p.evidence(series, bits, registrations)
            for w, cut in product(p.WINDOWS, (0, 5, 10)):
                frames = p.plan([(rows, 1)], w, cut)
                for period in (1, 3, 7):
                    for phase in range(1, period + 1):
                        actual = p.summarize(*frames, p.wake(w, period, phase))
                        seen = set()
                        first = reads = last = 0
                        for r, count in registrations.items():
                            cap = min(series[r] - 1, series[r] * (100 - cut) // 100)
                            for t in range(r + phase, r + w + 1, period):
                                seen.add(t)
                                reads += count
                                if 0 < series[t] <= cap:
                                    first += count
                                    if series[t] < next(
                                        v for v in series[:t][::-1] if v
                                    ):
                                        last += count
                                    break
                        self.assertEqual(
                            (reads, len(seen), first, last),
                            (
                                actual["reads"],
                                actual["sharedReads"],
                                actual["first"],
                                actual["last"][0],
                            ),
                        )

    def test_market_bytes_and_removals(self):
        old = [100, 100, 90, 90, None, 90, 94] + [100] * 21
        active = [Counter() for _ in range(28)]
        counts = Counter()
        p.sample({9: old}, {(1, 9): 3, (2, 9): 5}, counts, Counter(), active)
        self.assertEqual(counts["multiplePrices"], 1)
        self.assertEqual([d["delta14"] for d in active[2:8]], [1, 0, 1, 1, 1, 1])
        self.assertEqual(active[4]["tombstones"], 1)
        body = json.dumps([["12345678", 90]], separators=(",", ":")).encode()
        self.assertEqual(len(body), active[2]["allB"] + 1)

    def test_frozen_results(self):
        raw = p.OUT.read_bytes()
        data = json.loads(raw)
        self.assertEqual(p.canonical(p.report(data["inputs"])), raw)
        self.assertEqual(
            sum(x["counts"]["eligible"] for x in data["inputs"].values()), 180453
        )
        nov = data["samples"]["nov"]["14"]
        self.assertEqual(nov["cases"]["5-3-2"]["last"], [6304, 240, 8824])
        self.assertEqual(nov["cases"]["5-3-2"]["rise"], 1)
        self.assertEqual(nov["cases"]["5-1-1"]["first"], 16271)
        self.assertGreater(nov["costs"]["absentPlus"], nov["costs"]["allPlus"])
        data["inputs"]["nov"]["daily"][2]["all"] += 1
        with self.assertRaises(ValueError):
            p.verify_input(data["inputs"])

    @unittest.skipUnless(shutil.which("node"), "JS cross-check")
    def test_staggered_daily_products_with_js(self):
        gen = random.Random(9427)
        histories = [
            [gen.choice([0, 0, 87, 91, 95, 100, 100, 110]) for _ in range(28)]
            for _ in range(96)
        ]
        streams = [
            [[f"p{i}", str(seq[t])] for i, seq in enumerate(histories) if seq[t]]
            for t in range(28)
        ]
        expected = [
            [
                [f"p{i}", str(seq[t])]
                for i, seq in enumerate(histories)
                if f"high{w}" in p.mark(seq, t)
            ]
            for w in (7, 14)
            for t in range(1, 28)
        ]
        script = """
const watch = require('./tools/pricewindow.js')
const history = JSON.parse(require('fs').readFileSync(0, 'utf8'))
const out = []
for (const w of [7,14]) for (let t=1;t<history.length;t++)
  out.push(watch.select(history.slice(Math.max(0,t-w),t+1),'KRW'))
console.log(JSON.stringify(out))
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(streams),
            text=True,
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            timeout=10,
            check=True,
        )
        self.assertEqual(json.loads(result.stdout), expected)
