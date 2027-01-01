"""Reproducible small-history comparison for public recovery ordering."""

import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random

from tools import offerwatch_renew_tracegap as gaps
from tools import offerwatch_renew_tracegap_order as order

PRICES = (1, 2, gaps.MAX)
PARTIAL = tuple(product((*PRICES, None), (0, 1, None)))
FINAL = tuple(product(PRICES, (0, 1)))


def fill(row):
    price, stock = row
    return tuple(
        product(
            PRICES if price is None else [price], (0, 1) if stock is None else [stock]
        )
    )


def threshold(prefix, current):
    """No candidate if price never exceeded the cap after the last confirmed stop."""
    last = max((i + 1 for i, (_, ok) in enumerate(prefix) if not ok), default=0)
    return max([current, *(p for p, _ in prefix[last:])])


def independent_change(hypotheses, i):
    # Hold every other row fixed. At least one pair must yield different verdicts.
    seen = {}
    for rows, bound in hypotheses:
        key = rows[: i - 1] + rows[i:]
        if seen.setdefault(key, bound) != bound:
            return True
    return False


def sweep():
    c = Counter()
    for middle in product(PARTIAL, repeat=3):
        prefix = [(2, 1), *middle]
        variants = list(product(*map(fill, prefix)))
        for end in FINAL:
            history = [*prefix, end]
            c["histories"] += 1
            c["assignments"] += len(variants)
            data = {"A": history}
            base = gaps.plan(data)
            new = order.plan(data)
            if not base and not new:
                continue
            c["requested"] += 1
            scenarios = [(x, threshold(x, end[0])) for x in variants]
            for label, requests in (("base", base), ("new", new)):
                if not independent_change(scenarios, requests[0][1]):
                    c[label + "Unnecessary"] += 1
            for rows, limit in scenarios:
                c["repaired"] += 1
                source = {"A": [*rows, end]}
                for label, fn in (("base", gaps.recover), ("new", order.recover)):
                    restored, rounds = fn(data, source)
                    c[label + "Rows"] += sum(map(len, rounds))
                    c[label + "Rounds"] += len(rounds)
                    for cap in (1, 2, gaps.MAX - 1, gaps.MAX):
                        expected = "yes" if end[1] and end[0] <= cap < limit else "no"
                        if gaps.decision(restored["A"], cap) != expected:
                            raise AssertionError((data, source, label, cap))
    return c


def long_runs():
    """Only the second row changes between the stock interruption and control."""
    for n in (8, 16, 32, 64):
        for stock in (0, 1):
            start = [(1, 1), (2, stock)]
            partial = start + [(1, None)] * (n - 4) + [(None, 1), (1, 1)]
            source = start + [(1, 1)] * (n - 4) + [(2, 1), (1, 1)]
            data, archive = [
                gaps.parse(gaps.render({f"K{i}": h for i in range(64)}))
                for h in (partial, source)
            ]
            report = order.compare(data, archive)
            yield (
                n,
                stock,
                *(
                    report[key][metric]
                    for key in ("baseline", "pruned")
                    for metric in ("rows", "calls")
                ),
            )


def mixed_runs():
    """Fixed random draws, independent visibility rates per archive and per journal."""
    rng = Random(313)

    def masked(rows, rate):
        prefix = [(100, 1)]
        prefix.extend(
            tuple(x if rng.random() < rate else None for x in row) for row in rows[:-1]
        )
        return {"K": [*prefix, rows[-1]]}

    base = new = 0
    for _ in range(5000):
        n = rng.randrange(2, 65)
        rows = [
            (
                rng.choice([1, 100, gaps.MAX, rng.randrange(1, gaps.MAX)]),
                rng.choice([1, 1, 1, 1, 1, 1, 0]),
            )
            for _ in range(n - 1)
        ]
        data = masked(rows, rng.random())
        archive = masked(rows, rng.random())
        report = order.compare(data, archive)
        base += report["baseline"]["rows"]
        new += report["pruned"]["rows"]
    return base, new


class Order(unittest.TestCase):
    def test_mixed_coverage(self):
        self.assertEqual(mixed_runs(), (15323, 8833))

    def test_all_price_and_availability_completions(self):
        self.assertEqual(
            sweep(),
            Counter(
                histories=10368,
                assignments=82944,
                requested=1404,
                repaired=17282,
                baseRows=23298,
                baseRounds=23298,
                newRows=22866,
                newRounds=22866,
                baseUnnecessary=34,
                newUnnecessary=0,
            ),
        )

    def test_long_sequences_with_stop_and_control(self):
        for n, stock, base, count, new, calls in long_runs():
            expected = n - 3 if stock else 1
            self.assertEqual((base, count), (64 * (n - 3), n - 3))
            self.assertEqual((new, calls), (64 * expected, expected))

    def test_closed_prefix_has_no_effect_on_later_uncertain_price(self):
        data = {"A": [(2, 1), (1, 0), (1, None), (None, 1), (1, 1)]}
        archive = {"A": [(2, 1), (1, 0), (1, 1), (2, 1), (1, 1)]}
        result = order.compare(data, archive)
        self.assertEqual(result["baseline"]["rounds"], [[("A", 3)], [("A", 4)]])
        self.assertEqual(result["pruned"]["rounds"], [[("A", 4)]])
        self.assertTrue(result["sameDecisions"])

    def test_unknown_availability_must_not_be_treated_as_a_known_break(self):
        h = [(2, 1), (3, None), (1, None), (1, 1)]
        self.assertEqual(order.question(h), 3)
        self.assertEqual(order.question(h, {3}), 2)
        self.assertEqual(order.question(h, {2, 3}), None)
        self.assertEqual(order.question([*h, (1, None)]), 5)
        self.assertEqual(order.question([*h, (None, 0)]), None)
        self.assertIsNone(order.question([(1, 1), (None, 1), (gaps.MAX, 1)]))

    def test_compare_all_skipped_answers(self):
        for middle in product(PARTIAL, repeat=2):
            for end in PARTIAL:
                h = [(2, 1), *middle, end]
                data = {"A": h}
                for mask in range(8):
                    archive = {
                        "A": [
                            h[0],
                            *(
                                x
                                if mask & (1 << j)
                                else (x[0] or 3, 1 if x[1] is None else x[1])
                                for j, x in enumerate(h[1:])
                            ),
                        ]
                    }
                    result = order.compare(data, archive)
                    self.assertLessEqual(
                        result["pruned"]["rows"], result["baseline"]["rows"]
                    )
                    self.assertEqual(
                        result["pruned"]["unresolved"], result["baseline"]["unresolved"]
                    )

    def test_cli_portable_unresolved_and_conflicts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, module in (("order", order), ("gaps", gaps)):
                (root / f"{name}.py").write_bytes(Path(module.__file__).read_bytes())
            journal = {
                "A": [(2, 1), (1, 0), (1, None), (None, 1), (1, 1)],
                "B": [(1, 1)] * 4 + [(None, None)],
            }
            raw = gaps.render(journal)
            (root / "journal.csv").write_bytes(raw)
            (root / "archive.csv").write_bytes(raw)
            command = [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "order.py",
                "journal.csv",
                "archive.csv",
            ]
            run = subprocess.run(
                command, cwd=root, check=True, capture_output=True, timeout=15
            )
            doc = json.loads(run.stdout)
            self.assertTrue(doc["sameDecisions"])
            self.assertEqual(doc["baseline"]["calls"], 2)
            self.assertEqual(doc["pruned"]["calls"], 1)
            self.assertEqual(doc["pruned"]["rows"], 2)
            self.assertEqual(doc["pruned"]["unresolved"], ["A", "B"])
            self.assertEqual(doc["source"], gaps.tag(raw))
            self.assertEqual(doc["archive"], gaps.tag(raw))
            (root / "archive.csv").write_bytes(raw.replace(b"A,r2,1,0", b"A,r2,1,1"))
            run = subprocess.run(
                command, cwd=root, check=False, capture_output=True, timeout=15
            )
            self.assertEqual(run.returncode, 2)
            self.assertFalse(run.stdout)


if __name__ == "__main__":
    unittest.main()
