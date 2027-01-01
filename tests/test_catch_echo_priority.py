"""The local watch queue distinguishes last candidates from prior notifications."""

import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_batch_kit as kit
from optional import catch_echo_priority as study
from tools import offerwatch_catch_echo_cli as cli

priority = cli.priority


def example():
    return cli.example() | {
        "mode": "unseen",
        "shown": {
            "WX-3": {
                "id": 3,
                "unit": 93000,
                "fee": 0,
                "start_ms": 1000,
                "end_ms": 20000,
                "shown_ms": 2150,
            }
        },
    }


class Priority(unittest.TestCase):
    def test_shown_terms_are_deferred_not_dropped(self):
        data = example()
        result = priority.choose(**data)
        self.assertEqual(result["same_as_shown"], ["WX-3"])
        self.assertEqual(result["deferred"], ["WX-3"])
        self.assertEqual(result["check"], ["WX-4", "WX-2", "WX-1"])
        self.assertNotIn("WX-5", str(result))
        self.assertEqual(result["added"], ["WX-3", "WX-4"])
        data["limit"] = 100
        self.assertIn("WX-3", priority.choose(**data)["check"])

    def test_changed_fee_or_window_restores_priority(self):
        for field, value in (
            ("fee", 4000),
            ("unit", 92000),
            ("end_ms", 21000),
            ("start_ms", 2000),
        ):
            data = example()
            data["shown"]["WX-3"][field] = value
            result = priority.choose(**data)
            self.assertEqual(result["same_as_shown"], [])
            self.assertEqual(result["check"][0], "WX-3")
        data = example()
        del data["products"][2]["extensions"]["offerwatch_fare"]
        self.assertEqual(priority.choose(**data)["same_as_shown"], [])

    def test_earlier_deadline_can_lose_a_turn(self):
        data = example() | {"limit": 1, "shown": {}}
        data["products"][0]["extensions"]["offerwatch_notice"]["end"] = 7
        self.assertEqual(priority.choose(**data)["check"], ["WX-1"])
        data["mode"] = "added"
        self.assertEqual(priority.choose(**data)["check"], ["WX-3"])
        self.assertIn("WX-1", priority.choose(**data)["deferred"])

    def test_no_future_or_cross_product_history(self):
        for k, v in (
            ("id", 1),
            ("shown_ms", 2301),
            ("shown_ms", 999),
            ("shown_ms", False),
            ("unit", 0),
            ("fee", -1),
            ("fee", False),
            ("end_ms", 2150),
            ("extra", 1),
        ):
            data = example()
            data["shown"]["WX-3"][k] = v
            with self.assertRaises(ValueError):
                priority.choose(**data)
        bad = example()
        bad["shown"]["WX-5"] = bad["shown"]["WX-3"]
        for changes in (bad, {"consent": False}, {"mode": "always"}, {"shown": None}):
            with self.assertRaises(ValueError):
                priority.choose(**(example() | changes))

    def test_read_rebuild_needs_fresh_current_scope(self):
        data = example()
        products = data.pop("products")
        ids = data.pop("approved")

        def fetch(path, headers, deadline):
            for p in products:
                p["extensions"]["offerwatch_echo"] = {"check": headers[cli.echo.HEADER]}
            return cli.echo.Response(
                "shop",
                path,
                200,
                "private, no-store",
                None,
                cli.w.encode(products).encode(),
            )

        r = cli.echo.read(
            store="shop",
            approved=ids,
            consent=lambda: True,
            fetch=fetch,
            until_ms=3000,
            clock=lambda: 2000,
        )
        params = data | {"store": "shop", "origin_current": True}
        self.assertEqual(priority.rebuild(r, **params), priority.choose(**example()))
        for change in (
            {"now_ms": 3001},
            {"origin_current": False},
            {"store": "other"},
            {"consent": False},
        ):
            with self.assertRaises(ValueError):
                priority.rebuild(r, **(params | change))

    def test_age_and_queue_results_stay_in_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp, "CheckEnd.pyz")
            package.write_bytes(kit.package())

            def invoke(data):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", str(package), "echo-priority"],
                    input=cli.w.encode(data).encode(),
                    capture_output=True,
                    check=False,
                    cwd=tmp,
                    timeout=6,
                )

            data = example()
            p = invoke(data)
            self.assertEqual(p.returncode, 0)
            self.assertEqual(json.loads(p.stdout), priority.choose(**data))
            p = invoke(data | {"consent": False})
            self.assertEqual(p.returncode, 2)
            self.assertEqual(json.loads(p.stdout), {"status": "hold"})
            self.assertEqual(list(Path(tmp).iterdir()), [package])

    def test_planner_does_not_modify_inputs(self):
        data = example()
        old = copy.deepcopy(data)
        result = cli.execute(["echo-priority"], io.BytesIO(cli.w.encode(data).encode()))
        self.assertEqual(result, priority.choose(**data))
        self.assertEqual(old, data)

    def test_strong_control_and_later_visit(self):
        rows = json.loads(study.FILE.read_bytes())["rows"]
        self.assertEqual(len(rows), 72)
        for history in study.HISTORIES:
            subset = [r for r in rows if r["limit"] == 10 and r["history"] == history]
            scores = study.totals(subset)
            self.assertEqual({r["slots"] for r in scores.values()}, {70})
            self.assertEqual(scores["cheap"]["added"], scores["added"]["added"])
            self.assertEqual(scores["added"]["added"], 41)
            if history == "alternate":
                self.assertEqual(scores["unseen"]["first"], 65)
                self.assertGreater(
                    scores["unseen"]["two_visit_ceiling"],
                    scores["added"]["two_visit_ceiling"],
                )
            if history == "all":
                self.assertEqual(scores["closing"]["first"], 19)
                self.assertEqual(scores["unseen"]["first"], 41)
