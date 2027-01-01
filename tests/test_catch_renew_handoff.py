import json
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_handoff as app

A, B, C, D, E = (n + ".html" for n in app.STEMS)


def csv(*lines):
    return ("\n".join((app.HEADER, *lines)) + "\n").encode()


def row(case, route, state, expected=1, posts=1):
    start = f"{case},{route},{expected},1000,5000,1100,1200,204,"
    if state in ("unknown", "quiet"):
        return start + f",,,,{state},{posts}"
    cart = "" if state == "unverified" else "1250"
    last = 2299 if state == "short" else 2300
    hidden = 5000 if state == "late" else 4999
    return start + f"{cart},1300,{last},{hidden},shown,{posts}"


class Handoff(unittest.TestCase):
    def test_all_status_combinations(self):
        states = ("ok", "short", "late", "quiet", "unknown", "unverified", None)
        lines = []
        for i, combo in enumerate(product(states, repeat=3)):
            for route, state in zip((A, B, E), combo, strict=True):
                if state:
                    lines.append(row(i, route, state, posts=2 if route == B else 1))
        expected = app.evaluate(csv(*lines))
        self.assertEqual(expected, app.evaluate(csv(*reversed(lines))))
        self.assertEqual(expected["cases"], 342)
        self.assertEqual(expected["expected"], 342)
        self.assertEqual(expected["common"], 64)
        self.assertEqual(expected["common_expected"], 64)
        for name, counts in expected["routes"].items():
            self.assertEqual(counts["correct"], 49)
            self.assertEqual(counts["missed"], 147)
            self.assertEqual(counts["unknown"], 146)
            self.assertEqual(counts["common_correct"], 16)
            self.assertEqual(counts["gained"], 0 if name == A else 12)
            self.assertEqual(counts["lost"], 0 if name == A else 12)
            self.assertEqual(counts["net"], 0)
            self.assertEqual(counts["posts"], (2 if name == B else 1) * 294)
            self.assertEqual(counts["extra"], 64 if name == B else 0)
            self.assertFalse(counts["within"])

    def test_recovery_cost_includes_negative_excludes_unlabelled(self):
        lines = [
            row(1, A, "quiet"),
            row(1, B, "ok", posts=2),
            row(1, C, "ok"),
            row(2, A, "quiet", 0),
            row(2, B, "quiet", 0, 3),
            row(2, C, "quiet", 0),
            row(3, A, "quiet", ""),
            row(3, B, "ok", "", 400),
            row(3, C, "quiet", ""),
            row(4, A, "quiet"),
            row(4, B, "ok", posts=10),
            row(4, C, "unverified"),
        ]
        raw = csv(*lines)
        report = app.evaluate(raw)
        self.assertEqual(report["cases"], 4)
        self.assertEqual(report["common_negative"], 1)
        self.assertEqual(report["common_expected"], 1)
        self.assertEqual(report["unlabelled"], 1)
        b = report["routes"][B]
        self.assertEqual(
            b,
            {
                "posts": 415,
                "correct": 2,
                "missed": 0,
                "unknown": 0,
                "wrong": 0,
                "negative_unknown": 0,
                "common_posts": 5,
                "common_correct": 1,
                "gained": 1,
                "lost": 0,
                "net": 1,
                "extra": 3,
                "within": True,
            },
        )
        self.assertFalse(app.evaluate(raw, budget=2)["routes"][B]["within"])
        self.assertTrue(app.evaluate(raw, budget=0)["routes"][C]["within"])
        self.assertFalse(app.evaluate(raw, budget=0)["routes"][A]["within"])

    def test_no_gain_offset_for_lost_or_spurious_alerts(self):
        examples = [
            row(i, r, "quiet" if r == A else "ok") for i in (1, 2) for r in (A, B, C, D)
        ]
        self.assertFalse(app.evaluate(csv(*examples))["routes"][B]["within"])
        examples.extend(row(3, r, "quiet", 0) for r in (A, B, C, D))
        examples.extend(row(4, r, "quiet" if r == B else "ok") for r in (A, B, C, D))
        examples.extend(
            [row(5, A, "quiet", 0), row(5, B, "unknown", 0), row(5, C, "short", 0)]
        )
        report = app.evaluate(csv(*examples))
        self.assertEqual(report["common_negative"], 1)
        self.assertEqual(report["negative"], 2)
        counts = report["routes"]
        self.assertEqual(counts[B]["net"], 1)
        self.assertEqual(counts[B]["negative_unknown"], 1)
        self.assertEqual(counts[B]["lost"], 1)
        self.assertFalse(counts[B]["within"])
        self.assertEqual(counts[C]["wrong"], 1)
        self.assertFalse(counts[C]["within"])
        self.assertTrue(counts[D]["within"])
        self.assertEqual(counts[D]["negative_unknown"], 1)

    def test_unequal_coverage_and_formats(self):
        raw = csv(
            row(1, A, "ok"),
            row(2, E, "ok"),
            row(3, "a_primary.json", "quiet"),
            row(3, "c_receipt.json", "ok"),
            row(4, E, "unknown", 0),
            row(1, "c_receipt.json", "ok"),
        )
        self.assertEqual(app.evaluate(raw)["cases"], 3)
        self.assertEqual(app.evaluate(raw)["common"], 0)
        result = app.evaluate(raw, "json")
        self.assertEqual(result["cases"], 2)
        self.assertEqual(result["common"], 1)
        self.assertEqual(result["routes"]["a_primary.json"]["unknown"], 1)
        self.assertEqual(result["routes"]["c_receipt.json"]["gained"], 1)
        self.assertFalse(result["routes"]["c_receipt.json"]["within"])

    def test_budget_and_integer_limits(self):
        raw = csv(
            row(1, A, "quiet", posts=999999),
            row(1, E, "ok", posts=0),
            row(2, A, "quiet", 0),
            row(2, E, "quiet", 0),
        )
        result = app.evaluate(raw, budget=0)["routes"][E]
        self.assertEqual(result["extra"], -999999)
        self.assertTrue(result["within"])
        for limit in (True, False, 1.2, "3", -1, 1000000):
            with self.assertRaises(ValueError):
                app.evaluate(raw, budget=limit)
        self.assertTrue(app.evaluate(raw, budget=999999)["routes"][E]["within"])

    def test_reject_unknown_routes_and_invalid_rows_in_other_format(self):
        base = [row(1, A, "quiet"), row(1, B, "ok")]
        for extra in (
            [base[0]],
            [row(2, "x.html", "quiet")],
            [row(1, "a_primary.json", "quiet", 0)],
            [row(1, "a_primary.json", "quiet").replace(",5000,", ",5001,")],
            [row(2, "a_primary.json", "quiet")] * 2,
            [row(2, C, "quiet").replace(",204,", ",600,")],
        ):
            with self.assertRaises(ValueError):
                app.evaluate(csv(*base, *extra))
        for invalid in ("", "-1", "+1", "00", "02", "1.0", "1e2", "1 ", "١", 1000000):
            with self.assertRaises(ValueError):
                app.evaluate(
                    csv(*base, row(3, "a_primary.json", "quiet", posts=invalid))
                )
        for lines in ([row(1, C, "ok"), row(1, D, "ok")], [row(1, A, "ok")], []):
            with self.assertRaises(ValueError):
                app.evaluate(csv(*lines))
        for fmt in ("json", "HTML", None):
            with self.assertRaises(ValueError):
                app.evaluate(csv(*base), fmt)

    def test_accepted_text_forms_and_limits(self):
        lines = [row(f"private{i}", B if i % 2 else A, "quiet") for i in range(10000)]
        raw = csv(*lines)
        result = app.evaluate(raw)
        self.assertEqual(result["cases"], 10000)
        self.assertNotIn("private", json.dumps(result))
        for data in (raw[:-1], b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n")):
            self.assertEqual(app.evaluate(data), result)
        for bad in (
            None,
            b"",
            raw.replace(b",posts", b"", 1),
            raw.replace(b"\n", b"\r\n", 1),
            raw + b"\n",
            csv(*lines, row("oneMore", B, "ok")),
            raw + b"x" * app.diagnose.LIMIT,
        ):
            with self.assertRaises(ValueError):
                app.evaluate(bad)

    def test_repository_and_unpacked_cli(self):
        raw = csv(row("secret", A, "ok"), row("secret", B, "quiet"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = Path(app.__file__).resolve()
            tool = root / "evaluate.py"
            tool.write_bytes(src.read_bytes())
            (root / "diagnose.py").write_bytes(Path(app.diagnose.__file__).read_bytes())
            inp = root / "기록.csv"
            for script in (src, tool):
                cmd = [sys.executable, "-I", "-B", "-S", str(script), str(inp)]
                inp.write_bytes(raw)
                for args, budget in (((), 3), (("html", "42"), 42)):
                    run = subprocess.run(
                        [*cmd, *args], cwd=root, capture_output=True, check=True
                    )
                    self.assertEqual(
                        json.loads(run.stdout), app.evaluate(raw, budget=budget)
                    )
                for args, data in (
                    (("html", "01"), raw),
                    ((), raw + b"secret"),
                    ((), raw + b"\xff"),
                ):
                    inp.write_bytes(data)
                    run = subprocess.run(
                        [*cmd, *args], cwd=root, capture_output=True, check=False
                    )
                    self.assertNotEqual(run.returncode, 0)
                    self.assertFalse(run.stdout)
                    self.assertNotIn(b"secret", run.stderr)
