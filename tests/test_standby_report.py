"""Regression tests for the standalone, no-network paired screen report."""

import copy
import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import standby_report as app

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/standby/paired.json"
SCRIPT = ROOT / "tools/standby_report.py"


def shown(**changes):
    return {
        "first_ms": 240,
        "last_ms": 740,
        "amount_ok": True,
        "stock_ok": True,
        "withdrawn": False,
    } | changes


def batch():
    return {
        "deadline_ms": 800,
        "baseline": {"save_ms": 100, "idle_ms": 0, "checks": 1},
        "candidate": {"save_ms": 100, "idle_ms": 0, "checks": 1},
        "pairs": [
            {"eligible": True, "baseline": [], "candidate": [shown()]},
            {"eligible": False, "baseline": [], "candidate": []},
        ],
    }


def trial(*batches, source="pilot"):
    return app.report({"source": source, "batches": list(batches)})


class StandbyReport(unittest.TestCase):
    def test_local_cart_export_is_lab_evidence_only(self):
        data = app.report(json.loads(DEMO.with_name("lag.json").read_bytes()))
        self.assertEqual(
            (data["batches"], data["eligible"], data["ineligible"]), (18, 72, 72)
        )
        self.assertEqual(
            (data["baseline"]["on_time"], data["candidate"]["on_time"]), (5, 36)
        )
        self.assertEqual((data["paired"]["gained"], data["paired"]["lost"]), (31, 0))
        self.assertEqual(data["paired"]["checks_delta"], 0)
        for side in ("baseline", "candidate"):
            self.assertEqual(data[side]["checks"], 72)
            self.assertEqual(
                data[side]["measured"], {"save_ms": 0, "idle_ms": 0, "checks": 18}
            )
            self.assertIsNone(data[side]["save_p95_ms"])
            self.assertIsNone(data[side]["idle_ms"])
        self.assertEqual(
            data["gate"], {"status": "hold", "reasons": ["not_pilot", "cost_unknown"]}
        )

    def test_demo_as_standalone_cli_in_both_modes(self):
        def run(*args):
            return subprocess.run(
                [sys.executable, "-B", str(SCRIPT), str(DEMO), *args],
                check=True,
                text=True,
                capture_output=True,
                cwd=DEMO.parent,
            ).stdout

        data = json.loads(run("--json"))
        self.assertEqual(
            (data["source"], data["batches"], data["eligible"], data["ineligible"]),
            ("synthetic", 2, 6, 2),
        )
        self.assertEqual(
            data["paired"],
            {
                "gained": 3,
                "lost": 1,
                "both": 1,
                "neither": 1,
                "net": 2,
                "net_bounds": [1, 3],
                "save_delta_p95_ms": 5,
                "idle_delta_ms": 350,
                "checks_delta": 1,
            },
        )
        self.assertEqual(data["gate"]["status"], "stop")
        self.assertIn("합성 예시", run())
        self.assertIn("중단", app.korean(data))
        for field in ("first_ms", "last_ms", "pairs", "amount_ok", "deadline_ms"):
            self.assertNotIn('"' + field + '"', json.dumps(data))

    def test_timing_boundaries_and_safety_priority(self):
        for changes, success, status, reason in [
            ({}, 1, "review", None),
            ({"first_ms": 241}, 0, "hold", "no_gain"),
            ({"last_ms": 741}, 1, "hold", "margin"),
            ({"last_ms": 799}, 1, "hold", "margin"),
            ({"last_ms": 800}, 0, "stop", "unsafe"),
            ({"first_ms": 801, "last_ms": 1401}, 0, "stop", "unsafe"),
            ({"stock_ok": False}, 0, "stop", "unsafe"),
            ({"withdrawn": True}, 0, "stop", "unsafe"),
            ({"amount_ok": False}, 0, "stop", "unsafe"),
        ]:
            with self.subTest(changes=changes):
                b = batch()
                b["pairs"][0]["candidate"] = [shown(**changes)]
                result = trial(b)
                self.assertEqual(result["candidate"]["on_time"], success)
                self.assertEqual(result["candidate"]["missed"], 1 - success)
                self.assertEqual(result["gate"]["status"], status)
                if reason:
                    self.assertIn(reason, result["gate"]["reasons"])

    def test_nonexclusive_errors_and_negative_controls_in_both_arms(self):
        for side in ("baseline", "candidate"):
            b = batch()
            b["pairs"][0][side] = [shown(), shown(), shown()]
            b["pairs"][1][side] = [
                shown(stock_ok=False, amount_ok=False, last_ms=800, withdrawn=True)
            ]
            result = trial(b)
            self.assertEqual(result[side]["on_time"], 0)
            self.assertEqual(
                result[side]["unsafe"],
                {
                    "duplicate": 2,
                    "ineligible": 1,
                    "wrong_amount": 1,
                    "out_of_stock": 1,
                    "withdrawn": 1,
                    "late": 1,
                },
            )
            self.assertEqual(result["gate"]["status"], "stop")

    def test_all_observation_pairs_and_unknown_bounds(self):
        for a, b in product((None, [], [shown()]), repeat=2):
            with self.subTest(a=a, b=b):
                point = batch()
                point["pairs"][0].update(baseline=a, candidate=b)
                stats = trial(point)
                possibilities = [
                    int(y) - int(x)
                    for x, y in product(
                        (0, 1) if a is None else (bool(a),),
                        (0, 1) if b is None else (bool(b),),
                    )
                ]
                self.assertEqual(
                    stats["paired"]["net_bounds"],
                    [min(possibilities), max(possibilities)],
                )
                self.assertEqual(stats["paired"]["net"], int(bool(b)) - int(bool(a)))
                for arm, event in (("baseline", a), ("candidate", b)):
                    self.assertEqual(stats[arm]["missed"], int(not event))
                    self.assertEqual(stats[arm]["absent"], int(event == []))
                    self.assertEqual(stats[arm]["unknown"], int(event is None))
                if a is None or b is None:
                    self.assertIn("unknown", stats["gate"]["reasons"])
        b = batch()
        b["pairs"][1]["candidate"] = None
        result = trial(b)
        self.assertEqual(result["candidate"]["unknown_ineligible"], 1)
        self.assertEqual(result["paired"]["net_bounds"], [1, 1])
        self.assertEqual(result["gate"]["status"], "hold")

    def test_costs_once_per_save_and_paired_nearest_rank(self):
        records = [batch() for _ in range(20)]
        for i, point in enumerate(records):
            point["baseline"]["save_ms"] = i + 1
            point["candidate"]["save_ms"] = 20 - i
        records[-1]["pairs"] *= 10
        result = trial(*records)
        for side in ("baseline", "candidate"):
            self.assertEqual(result[side]["save_p95_ms"], 19)
            self.assertEqual(result[side]["checks"], 20)
        self.assertEqual(result["paired"]["save_delta_p95_ms"], 17)
        self.assertIn("save_slower", result["gate"]["reasons"])

    def test_missing_costs_are_unknown_and_lab_cannot_pass(self):
        b = batch()
        b["candidate"] = {"save_ms": None, "idle_ms": None, "checks": None}
        data = trial(batch(), b)
        self.assertEqual(
            data["candidate"]["measured"], {"save_ms": 1, "idle_ms": 1, "checks": 1}
        )
        for key in ("save_p95_ms", "idle_ms", "checks"):
            self.assertIsNone(data["candidate"][key])
        for key in ("save_delta_p95_ms", "idle_delta_ms", "checks_delta"):
            self.assertIsNone(data["paired"][key])
        self.assertEqual(data["gate"], {"status": "hold", "reasons": ["cost_unknown"]})
        self.assertIn("미측정", app.korean(data))
        for source in ("lab", "synthetic"):
            self.assertEqual(
                trial(batch(), source=source)["gate"],
                {"status": "hold", "reasons": ["not_pilot"]},
            )
        b = batch()
        b["candidate"].update(checks=2, idle_ms=10)
        self.assertEqual(
            trial(b)["gate"],
            {"status": "hold", "reasons": ["more_idle", "more_checks"]},
        )

    def test_closed_fields_and_exact_types(self):
        original = {"source": "pilot", "batches": [batch()]}
        for path, bad in [
            (("source",), "store-name"),
            (("batches",), []),
            (("batches", 0, "deadline_ms"), 0),
            (("batches", 0, "deadline_ms"), True),
            (("batches", 0, "candidate", "save_ms"), 0.0),
            (("batches", 0, "baseline", "checks"), 10_000_001),
            (("batches", 0, "pairs"), []),
            (("batches", 0, "pairs", 0, "eligible"), 1),
            (("batches", 0, "pairs", 0, "candidate"), {}),
            (("batches", 0, "pairs", 0, "candidate", 0, "stock_ok"), "yes"),
            (("batches", 0, "pairs", 0, "candidate", 0, "first_ms"), 741),
            (("batches", 0, "pairs", 0, "candidate", 0, "first_ms"), -1),
            (("batches", 0, "pairs", 0, "candidate", 0, "last_ms"), app.MAX_MS + 1),
        ]:
            with self.subTest(path=path, bad=bad), self.assertRaises(app.Invalid):
                data = copy.deepcopy(original)
                obj = data
                for part in path[:-1]:
                    obj = obj[part]
                obj[path[-1]] = bad
                app.report(data)
        b = original["batches"][0]
        pair = b["pairs"][0]
        for obj in (original, b, b["baseline"], pair, pair["candidate"][0]):
            obj["url"] = "private"
            with self.assertRaises(app.Invalid):
                app.report(original)
            del obj["url"]
        del pair["baseline"]
        with self.assertRaises(app.Invalid):
            app.report(original)

    def test_cli_rejects_untrusted_data_without_echo(self):
        token = "private@example.invalid"
        with TemporaryDirectory() as temp:
            path = Path(temp) / token
            raw = DEMO.read_text("utf-8")
            for body in (
                None,
                b"\xff",
                b"[" * 2000,
                b" " * (app.MAX_BYTES + 1),
                raw.replace('"source":', '"source":"synthetic","source":', 1).encode(),
                raw.replace("synthetic", token).encode(),
                raw.replace("110,", "NaN,", 1).encode(),
                raw.replace("110,", "Infinity,", 1).encode(),
                raw.replace("110,", '"' + token + '",', 1).encode(),
            ):
                if body is not None:
                    path.write_bytes(body)
                out, err = io.StringIO(), io.StringIO()
                with redirect_stderr(err), redirect_stdout(out):
                    self.assertEqual(app.main([str(path), "--json"]), 2)
                self.assertEqual(out.getvalue(), "")
                self.assertTrue(err.getvalue())
                self.assertNotIn(token, err.getvalue())
            result = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), str(path), "--" + token],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(token, result.stdout + result.stderr)
