import json
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_bridge as app

A, B, C, D, E = (name + ".html" for name in app.STEMS)


def csv(*lines):
    return ("\n".join((app.HEADER, *lines)) + "\n").encode()


def row(case, route, state="quiet", expected=1, cost="1,0,0"):
    start = f"{case},{route},{expected},1000,5000,"
    if state in ("unknown", "quiet"):
        return start + f",,,,,,,{state},{cost}"
    cart = "" if state == "unverified" else "1250"
    last = 2299 if state == "short" else 2300
    hidden = 5000 if state == "late" else 4999
    return start + f"1100,1200,200,{cart},1300,{last},{hidden},shown,{cost}"


class BridgeComparison(unittest.TestCase):
    def test_recovered_at_lower_total_cost_and_higher_get_bytes(self):
        raw = csv(
            row(1, B, "ok", cost="0,50,100"),
            row(1, D, "ok", cost="0,5,199"),
            row(2, B, cost="0,50,300"),
            row(2, D, "ok", cost="0,5,399"),
            row(3, B, "quiet", 0, "0,50,0"),
            row(3, D, "quiet", 0, "0,5,0"),
        )
        with self.assertRaises(ValueError):
            app.evaluate(raw)
        result = app.evaluate(raw, baseline="b_fast")
        self.assertEqual(result["baseline"], "b_fast")
        self.assertEqual((result["common_expected"], result["common_negative"]), (2, 1))
        self.assertEqual(
            result["routes"][D],
            {
                "posts": 0,
                "gets": 15,
                "get_bytes": 598,
                "correct": 2,
                "missed": 0,
                "unknown": 0,
                "wrong": 0,
                "negative_unknown": 0,
                "common_posts": 0,
                "common_gets": 15,
                "common_get_bytes": 598,
                "common_correct": 2,
                "gained": 1,
                "lost": 0,
                "net": 1,
                "extra": -135,
                "extra_get_bytes": 198,
                "safe": True,
            },
        )
        slow = app.evaluate(raw, "html", "d_history")["routes"][B]
        self.assertEqual((slow["gained"], slow["lost"], slow["net"]), (0, 1, -1))
        self.assertEqual((slow["extra"], slow["extra_get_bytes"]), (135, -198))
        self.assertFalse(slow["safe"])

    def test_safety_requires_complete_positive_and_negative_controls(self):
        good = [row(1, A), row(1, E, "ok", cost="2,8,375")]
        negative = [row(2, A, expected=0), row(2, E, expected=0)]
        for lines in (good, negative):
            self.assertFalse(app.evaluate(csv(*lines))["routes"][E]["safe"])
        complete = good + negative
        e = app.evaluate(csv(*complete))["routes"][E]
        self.assertEqual((e["extra"], e["net"], e["safe"]), (9, 1, True))
        for extra in (
            [row(3, A, "ok"), row(3, E)],
            [row(3, A, "unverified"), row(3, E, "ok")],
            [row(3, A, "ok"), row(3, E, "unknown")],
            [row(3, A, "quiet", 0), row(3, E, "short", 0)],
            [row(3, A, "quiet", 0), row(3, E, "unknown", 0)],
            [row(3, A)],
            [row(3, E, "ok", "")],
            [row(1, C)],
        ):
            with self.subTest(extra=extra):
                self.assertFalse(
                    app.evaluate(csv(*complete, *extra))["routes"][E]["safe"]
                )

    def test_missing_wrong_and_unlabelled_are_not_credited(self):
        data = csv(
            row(1, A),
            row(1, E, "ok", cost="1,6,387"),
            row(2, A, "quiet", 0),
            row(2, E, "late", 0, "2,4,88"),
            row(3, A, "quiet", 0),
            row(3, E, "unknown", 0, "1,3,0"),
            row(4, A, "unknown"),
            row(4, E, "ok", cost="1,8,227"),
            row(5, A),
            row(6, E, "ok", "", "3,1,3"),
        )
        s = app.evaluate(data)
        self.assertEqual((s["common"], s["cases"], s["unlabelled"]), (2, 6, 1))
        e = s["routes"][E]
        self.assertEqual((e["wrong"], e["negative_unknown"], e["unknown"]), (1, 1, 1))
        self.assertEqual((e["correct"], e["common_correct"], e["gained"]), (2, 1, 1))
        self.assertEqual((e["posts"], e["gets"], e["get_bytes"]), (8, 22, 705))
        self.assertEqual((e["extra"], e["extra_get_bytes"]), (11, 475))
        self.assertFalse(e["safe"])

    def test_every_timing_combination_and_reference(self):
        states = ("ok", "short", "late", "quiet", "unknown", "unverified", None)
        lines = [
            row(i, route, state)
            for i, trio in enumerate(product(states, repeat=3))
            for route, state in zip((A, B, E), trio, strict=True)
            if state
        ]
        for ref in (A, B, E):
            stem = ref.split(".")[0]
            result = app.evaluate(csv(*lines), baseline=stem)
            self.assertEqual(result, app.evaluate(csv(*reversed(lines)), "html", stem))
            self.assertEqual((result["cases"], result["common_expected"]), (342, 64))
            for name, route in result["routes"].items():
                self.assertEqual(
                    (route["correct"], route["missed"], route["unknown"]),
                    (49, 147, 146),
                )
                self.assertEqual(route["common_correct"], 16)
                n = 0 if name == ref else 12
                self.assertEqual((route["gained"], route["lost"]), (n, n))
                self.assertEqual(route["net"], 0)
                self.assertFalse(route["safe"])

    def test_whole_file_validation_and_scope_by_format(self):
        lines = [row(1, A), row(1, B), row(2, A, expected=0), row(2, B, expected=0)]
        other = row(1, "e_bridge.json", "ok", cost="0,4,100")
        mixed = csv(*lines, other, row(1, "a_guard.json"), row(3, "a_guard.json"))
        self.assertEqual(app.evaluate(csv(*lines)), app.evaluate(mixed))
        stats = app.evaluate(mixed, "json")
        self.assertEqual((stats["cases"], stats["common"]), (2, 1))
        self.assertEqual(stats["routes"]["e_bridge.json"]["gained"], 1)
        for extras in (
            [other, other],
            [lines[0]],
            [other.replace("1000,", "1001,")],
            [other.replace("5000,", "4998,")],
            [other.replace(",1,1000,", ",0,1000,")],
            [other.replace(",200,", ",601,")],
            [other.replace(",1200,", ",900,")],
            [row(1, "x.html")],
            [row(1, "a_guard.csv")],
        ):
            with self.assertRaises(ValueError):
                app.evaluate(csv(*lines, *extras))
        for fmt, ref in (
            ("html", A),
            ("html", "e_bridge"),
            ("json", "b_fast"),
            ("XML", "a_guard"),
        ):
            with self.assertRaises(ValueError):
                app.evaluate(mixed, fmt, ref)
        for data in (csv(lines[0]), csv(*lines[1::2]), csv()):
            with self.assertRaises(ValueError):
                app.evaluate(data)

    def test_numeric_boundaries(self):
        first = row(1, A, cost="0,0,0")
        data = csv(first, row(1, B, cost="999999,999999,999999999"))
        b = app.evaluate(data)["routes"][B]
        self.assertEqual((b["extra"], b["extra_get_bytes"]), (1999998, 999999999))
        invalid = [
            "0,0,1",
            "1000000,1,0",
            "0,1000000,0",
            "0,1,1000000000",
            "1,2",
            "1,2,3,4",
        ]
        for val in ("", "-1", "+1", "00", "01", "1.0", "1e0", " 1", "١"):
            invalid.extend((f"{val},1,0", f"1,{val},0", f"1,1,{val}"))
        for cost in invalid:
            with self.assertRaises(ValueError):
                app.evaluate(csv(first, row(1, B), row(1, "a_guard.json", cost=cost)))

    def test_size_line_endings_and_no_identifiers_in_output(self):
        lines = [row(f"sensitive{i}", A if i % 2 else E) for i in range(10_000)]
        data = csv(*lines)
        result = app.evaluate(data)
        self.assertEqual(result["cases"], 10000)
        self.assertNotIn("sensitive", json.dumps(result))
        for altered in (data[:-1], b"\xef\xbb\xbf" + data.replace(b"\n", b"\r\n")):
            self.assertEqual(app.evaluate(altered), result)
        for bad in (
            None,
            b"",
            data.replace(b"get_bytes", b"bytes", 1),
            data.replace(b"\n", b"\r\n", 1),
            data + b"\n",
            csv(*lines, row("extra", B)),
            data + b"x" * app.diagnose.LIMIT,
        ):
            with self.assertRaises(ValueError):
                app.evaluate(bad)

    def test_command_line_and_isolated_zip_layout(self):
        raw = csv(row("private", A), row("private", E, "ok"))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = Path(app.__file__).resolve()
            packed = folder / "evaluate.py"
            packed.write_bytes(src.read_bytes())
            (folder / "diagnose.py").write_bytes(
                Path(app.diagnose.__file__).read_bytes()
            )
            path = folder / "가격 기록.csv"
            for script in (src, packed):
                cmd = [sys.executable, "-I", "-B", "-S", str(script), str(path)]
                path.write_bytes(raw)
                for args in ((), ("html", "e_bridge")):
                    proc = subprocess.run(
                        [*cmd, *args], cwd=folder, capture_output=True, check=True
                    )
                    self.assertEqual(json.loads(proc.stdout), app.evaluate(raw, *args))
                for args, data in (
                    (("html", "e_bridge.html"), raw),
                    ((), raw + b"private"),
                    ((), raw + b"\xff"),
                ):
                    path.write_bytes(data)
                    proc = subprocess.run(
                        [*cmd, *args], cwd=folder, capture_output=True, check=False
                    )
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertFalse(proc.stdout)
                    self.assertNotIn(b"private", proc.stderr)
