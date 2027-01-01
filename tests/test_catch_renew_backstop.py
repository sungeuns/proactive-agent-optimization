import json
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_backstop as app

NAMES = ("d_early.html", "b_late.html", "e_joined.html")


def csv(*lines):
    return ("\n".join((app.diagnose.HEADER, *lines)) + "\n").encode()


def row(case, route, status, expected=1, shown=2000):
    start = f"{case},{route},{expected},1000,5000,1050,1100,204,"
    if status in ("quiet", "unknown"):
        return start + f",,,,{status}"
    if status == "cart":
        return start + "1400,,,,quiet"
    last = shown + (999 if status == "short" else 1000)
    hidden = 5000 if status == "late" else last + 1
    cart = "" if status == "unverified" else "1400"
    return start + f"{cart},{shown},{last},{hidden},shown"


class Backstop(unittest.TestCase):
    def test_all_three_states_with_missing_and_unverifiable_rows(self):
        statuses = ["yes", "short", "late", "quiet", "unknown", "unverified", None]
        lines = []
        for i, values in enumerate(product(statuses, repeat=3)):
            for route, state in zip(NAMES, values, strict=True):
                if state:
                    lines.append(row(i, route, state))
        result = app.compare(csv(*lines))
        self.assertEqual(app.compare(csv(*reversed(lines))), result)
        # 7^3 states, one fully absent, 4 evaluable states per route.
        self.assertEqual(result["expected"], 342)
        self.assertEqual(
            result["pair"],
            {
                "both": 7,
                "early_only": 21,
                "late_only": 21,
                "neither": 63,
                "unknown": 230,
            },
        )
        self.assertEqual(
            result["triple"],
            {
                "comparable": 64,
                "unknown": 278,
                "early": 16,
                "late": 16,
                "joined": 16,
                "either": 28,
                "gained": 12,
                "lost": 12,
                "joined_only": 9,
                "either_only": 21,
            },
        )
        self.assertEqual(result["timing"]["comparable"], 7)
        for counts in result["routes"].values():
            self.assertEqual(counts["correct"], 49)
            self.assertEqual(counts["unknown"], 146)
            self.assertEqual(counts["carts"], 147)

    def test_observed_combination_may_differ_from_either_alone(self):
        lines = [
            row(i, route, status)
            for i, states in enumerate(
                [
                    ("yes", "yes", "quiet"),
                    ("quiet", "quiet", "yes"),
                    ("quiet", "yes", "yes"),
                    ("yes", "quiet", "unknown"),
                ]
            )
            for route, status in zip(NAMES, states, strict=True)
        ]
        result = app.compare(csv(*lines))
        self.assertEqual(result["pair"]["unknown"], 0)
        self.assertEqual(result["triple"]["unknown"], 1)
        self.assertEqual(result["triple"]["either_only"], 1)
        self.assertEqual(result["triple"]["joined_only"], 1)
        self.assertEqual(result["triple"]["gained"], 2)
        self.assertEqual(result["triple"]["lost"], 1)
        self.assertIsNone(result["timing"]["median_saved_ms"])

    def test_timing_uses_matched_shown_pairs_without_late_route(self):
        lines = []
        for i, delta in enumerate([-35, -10, 0, 238]):
            lines.extend(
                [
                    row(i, "fast", "yes", shown=2000 + delta),
                    row(i, "combined", "yes"),
                ]
            )
        lines.append(row(0, "second", "yes"))
        result = app.compare(csv(*lines), "fast", "second", "combined")
        self.assertEqual(result["triple"]["comparable"], 1)
        self.assertEqual(
            result["timing"],
            {
                "comparable": 4,
                "joined_faster": 1,
                "early_faster": 2,
                "tied": 1,
                "median_saved_ms": -10,
            },
        )

    def test_adverse_and_unknown_negative_screens(self):
        data = csv(
            row(1, NAMES[0], "unverified", 0),
            row(1, NAMES[1], "unknown", 0),
            row(1, NAMES[2], "cart", 0),
            row(2, NAMES[2], "late", 0),
            row(3, NAMES[0], "yes", ""),
            row(4, "another", "yes"),
        )
        result = app.compare(data)
        self.assertEqual(result["expected"], 0)
        self.assertEqual(result["negative"], 2)
        self.assertEqual(result["unlabelled"], 1)
        self.assertEqual(sum(result["pair"].values()), 0)
        self.assertEqual(sum(result["triple"].values()), 0)
        self.assertEqual(
            result["routes"][NAMES[0]],
            {
                "correct": 0,
                "unknown": 0,
                "wrong": 1,
                "negative_unknown": 1,
                "carts": 1,
            },
        )
        self.assertEqual(result["routes"][NAMES[1]]["negative_unknown"], 2)
        self.assertEqual(result["routes"][NAMES[2]]["carts"], 2)
        self.assertEqual(result["routes"][NAMES[2]]["wrong"], 1)
        self.assertNotIn("another", result["routes"])

    def test_reject_ambiguous_or_bad_inputs_even_for_unused_routes(self):
        valid = [row(1, n, "yes") for n in NAMES]
        for routes in (("x", "y", "z"), (True, *NAMES[:2]), (*NAMES[:2], NAMES[1])):
            with self.assertRaises(ValueError):
                app.compare(csv(*valid), *routes)
        other = row(1, "other", "yes")
        for extra in (
            [valid[0]],
            [other, other],
            [other.replace(",1000,", ",1001,")],
            [row(1, "other", "yes", 0)],
            ["bad line"],
            [other.replace(",5000,", ",6000,")],
        ):
            with self.assertRaises(ValueError):
                app.compare(csv(*valid, *extra))

    def test_limit_and_privacy(self):
        lines = [row(f"private{i}", NAMES[i % 3], "quiet") for i in range(10_000)]
        result = app.compare(csv(*lines))
        self.assertEqual(result["pair"]["unknown"], 10_000)
        self.assertNotIn("private", json.dumps(result))
        with self.assertRaises(ValueError):
            app.compare(csv(*lines, row("x", NAMES[0], "quiet")))

    def test_standalone_and_repository_cli(self):
        data = csv(*(row("secret", name, "yes") for name in NAMES))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = Path(app.__file__).resolve()
            (root / "compare.py").write_bytes(src.read_bytes())
            (root / "diagnose.py").write_bytes(Path(app.diagnose.__file__).read_bytes())
            sample = root / "sample.csv"
            for script in (src, root / "compare.py"):
                cmd = [sys.executable, "-I", "-B", "-S", str(script), str(sample)]
                sample.write_bytes(data)
                for names in ((), NAMES[::-1]):
                    run = subprocess.run(
                        [*cmd, *names], cwd=root, capture_output=True, check=True
                    )
                    self.assertEqual(json.loads(run.stdout), app.compare(data, *names))
                sample.write_bytes(data + b"secret")
                failed = subprocess.run(cmd, cwd=root, capture_output=True, check=False)
                self.assertNotEqual(failed.returncode, 0)
                self.assertFalse(failed.stdout)
                self.assertNotIn(b"secret", failed.stderr)
