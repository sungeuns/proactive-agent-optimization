"""Local queue planning and command dispatch. No live shop or notification service."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from optional import catch_batch_kit as kit
from tools import offerwatch_catch_echo_cli as cli
from tools.offerwatch_catch_echo_private import review_selected


class Commands(unittest.TestCase):
    def invoke(self, command, data=b"", *args, code=0):
        raw = data if isinstance(data, bytes) else cli.w.encode(data).encode()
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["CheckEnd.pyz", command, *args]),
            patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))),
            redirect_stdout(output),
        ):
            self.assertEqual(cli.main(), code)
        value = json.loads(output.getvalue())
        if code:
            self.assertEqual(value, {"status": "hold"})
        return value

    def test_demo_and_example_rebuild_same_queue_without_private_output(self):
        data = self.invoke("echo-example")
        demo = self.invoke("echo-demo")
        self.assertTrue(demo["simulation"])
        self.assertEqual((demo["attempts"], demo["orders"], demo["sent"]), (2, 0, 0))
        self.assertEqual(demo["previous"], data["previous"])
        self.assertEqual(demo["previous_only"], ["WX-2", "WX-1"])
        with patch.object(
            cli.echo, "read", side_effect=AssertionError("file input must stay offline")
        ):
            plan = self.invoke("echo-plan", data)
        self.assertEqual(plan, demo["plan"])
        self.assertEqual(
            plan,
            {
                "check": ["WX-3", "WX-4", "WX-2"],
                "added": ["WX-3", "WX-4"],
                "hold": ["WX-6"],
                "removed": ["WX-6"],
                "deferred": ["WX-1"],
            },
        )
        self.assertNotIn("WX-5", cli.w.encode(plan))

    def test_standalone_zipapp_and_packaged_guides(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder, "CheckEnd.pyz")
            app.write_bytes(kit.package())
            with zipfile.ZipFile(app) as archive:
                self.assertEqual(
                    archive.read("ECHO.ko.md"), kit.ECHO_GUIDE.read_bytes()
                )
                self.assertEqual(
                    archive.read(kit.ECHO_HELPER.name), kit.ECHO_HELPER.read_bytes()
                )
                self.assertIn(
                    "tools/offerwatch_catch_echo_private.py", archive.namelist()
                )

            def run(command, raw=b"", code=0):
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", app.name, command],
                    input=raw,
                    cwd=folder,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual((proc.returncode, proc.stderr), (code, b""))
                return proc.stdout

            data = run("echo-example")
            demo = json.loads(run("echo-demo"))
            self.assertEqual(json.loads(run("echo-plan", data)), demo["plan"])
            self.assertEqual(json.loads(run("echo-plan", b"{}", 2)), {"status": "hold"})
            self.assertEqual(
                json.loads(run("echo-path", b'{"approved":{"A":1}}')),
                {"path": cli.echo.path({"A": 1})},
            )
            self.assertEqual(list(app.parent.iterdir()), [app])

    def test_saved_origin_responses_rank_new_candidates_by_checked_total(self):
        folder = Path(__file__).resolve().parents[1] / "results/measured"
        for filename in ("catch-echo.json", "catch-echo-repeat.json"):
            doc = json.loads((folder / filename).read_bytes())
            # Same hypothetical prior watch queue for both shipping directions.
            request = cli.example() | {
                "approved": doc["ids"],
                "products": json.loads(doc["last"]["raw"]),
                "now_ms": doc["now"],
                "watches": list(doc["ids"]),
                "limit": 2,
            }
            totals = {b["sku"]: b["total"] for b in doc["control"]}
            new = sorted(
                set(totals) - set(request["previous"]),
                key=lambda s: (totals[s], s),
            )
            result = self.invoke("echo-plan", request)
            self.assertEqual(result["check"], new[:2])
            self.assertEqual(result["added"], new)
            self.assertEqual(set(result["check"] + result["deferred"]), set(totals))
            self.assertFalse(result["hold"] or result["removed"])

    def test_host_recipe_checks_selected_quotes_without_a_subset_request(self):
        data = self.invoke("echo-example")
        path = self.invoke("echo-path", {"approved": data["approved"]})["path"]
        calls = []

        def fetch(route, headers, _deadline):
            calls.append(route)
            products = cli.example()["products"]
            for item in products:
                item["extensions"]["offerwatch_echo"] = {
                    "check": headers[cli.echo.HEADER]
                }
            return cli.echo.Response(
                "lab",
                route,
                200,
                "private, no-store",
                None,
                cli.w.encode(products).encode(),
            )

        def read(now):
            return cli.echo.read(
                store="lab",
                approved=data["approved"],
                fetch=fetch,
                consent=lambda: True,
                until_ms=3000,
                clock=lambda: now,
            )

        options = {
            k: v for k, v in data.items() if k not in ("approved", "products", "now_ms")
        }
        queue = cli.scan.rebuild(
            read(1500),
            store="lab",
            origin_current=True,
            now_ms=1600,
            **options,
        )
        self.assertEqual(queue, self.invoke("echo-plan", data))
        receipts, _ = cli.original._sample(93000, 93000, known=True)
        entries = {s: receipts["entries"][s] for s in queue["check"]}
        final = read(2100)
        args = {
            "entries": entries,
            "store": "lab",
            "now_ms": 2300,
            "consent": True,
            "origin_current": True,
            "kr_single": True,
        }
        result = review_selected(final, **args)
        self.assertEqual(set(result), set(queue["check"]))
        self.assertTrue(all(item["status"] == "matched" for item in result.values()))
        self.assertEqual(calls, [path, path])
        with self.assertRaises(ValueError):
            final.review(**args)
        for invalid in (
            {"consent": False},
            {"origin_current": False},
            {"entries": {}},
            {"store": "other"},
        ):
            with self.assertRaises(ValueError):
                review_selected(final, **(args | invalid))

    def test_path_uses_public_group_only(self):
        example = self.invoke("echo-example")
        request = {"approved": example["approved"]}
        result = self.invoke("echo-path", request)
        self.assertEqual(result, {"path": cli.echo.path(request["approved"])})
        self.assertIn("WX-5", result["path"])
        self.assertIn("extensions.offerwatch_echo", result["path"])
        self.assertNotIn("X-OfferWatch-Check", result["path"])
        self.invoke("echo-path", example, code=2)
        for invalid in (
            {},
            {"A": 0},
            {"0": 3},
            {"A": True},
            {"a": 1, "A": 2},
            {"A": 7, "B": 7},
        ):
            self.invoke("echo-path", {"approved": invalid}, code=2)

    def test_prior_empty_unknown_and_zero_budget(self):
        data = cli.example() | {"previous": [], "limit": 0}
        result = self.invoke("echo-plan", data)
        self.assertEqual(result["check"], [])
        self.assertEqual(result["deferred"], result["added"])
        self.assertEqual(result["removed"], [])
        self.assertEqual(len(result["added"]), 4)
        data["limit"] = 100
        row = next(r for r in data["products"] if r["sku"] == "WX-3")
        row["extensions"].pop("offerwatch_fare")
        self.assertEqual(self.invoke("echo-plan", data)["check"][-1], "WX-3")
        data["products"].remove(row)
        self.assertEqual(self.invoke("echo-plan", data)["hold"], ["WX-3", "WX-6"])

    def test_expiry_priority_and_candidate_boundaries(self):
        data = cli.example()
        first = next(r for r in data["products"] if r["sku"] == "WX-1")
        first["extensions"]["offerwatch_notice"]["end"] = 10
        self.assertEqual(self.invoke("echo-plan", data)["check"][0], "WX-1")
        closing = self.invoke("echo-plan", data | {"now_ms": 6000})
        self.assertEqual(closing["removed"], ["WX-1", "WX-6"])
        self.assertEqual(closing["added"], ["WX-3", "WX-4"])
        self.assertFalse(self.invoke("echo-plan", data | {"now_ms": 999})["check"])
        data["products"].reverse()
        limited = self.invoke("echo-plan", data | {"cap": 93000})
        self.assertEqual(limited["check"], ["WX-3", "WX-4"])
        self.assertEqual(limited["removed"], ["WX-1", "WX-2", "WX-6"])
        # WX-4 has a higher estimated total. The advisory queue keeps it for a real quote.
        self.assertEqual(self.invoke("echo-plan", data | {"cap": 91000})["check"], [])

    def test_hundred_approved_items_and_one_local_watch(self):
        data = cli.example()
        row = data["products"][0]
        approved = {f"S-{n}": n for n in range(1, 101)}
        data.update(
            approved=approved,
            products=[row | {"sku": s, "id": i} for s, i in approved.items()],
            watches=["S-100"],
            previous=[],
        )
        self.assertEqual(self.invoke("echo-plan", data)["check"], ["S-100"])
        data["approved"]["S-101"] = 101
        self.invoke("echo-plan", data, code=2)

    def test_reject_inconsistent_scope_permissions_and_untrusted_claims(self):
        data = cli.example()
        for bad in (
            {"watches": []},
            {"watches": ["X"]},
            {"watches": ["WX-1", "WX-1"]},
            {"previous": ["WX-5"]},
            {"previous": ["WX-1", "WX-1"]},
            {"previous": {}},
            {"consent": 1},
            {"kr_single": False},
            {"fresh": True},
            {"origin_current": True},
            {"limit": True},
            {"limit": 101},
            {"limit": -1},
            {"cap": 0},
            {"now_ms": False},
            {"entries": {"private": "ignored"}},
        ):
            self.invoke("echo-plan", data | bad, code=2)
        data["products"][0]["id"] = 1000
        self.invoke("echo-plan", data, code=2)

    def test_malformed_or_extra_arguments_are_held(self):
        for raw in (
            b"",
            b"[]",
            b"\xff",
            b'{"approved":{"A":1,"A":2}}',
            b'{"approved":{"A":1.0}}',
            b'{"approved":{"A":NaN}}',
            b'{"approved":{"A":1}}' + b" " * cli.inputs.LIMIT,
        ):
            self.invoke("echo-path", raw, code=2)
        for command in ("echo-demo", "echo-example", "echo-path", "echo-plan"):
            self.invoke(command, b"", "unexpected", code=2)

    def test_previous_command_chain_is_unchanged(self):
        self.assertEqual(self.invoke("fare-demo")["down"]["selective"]["wrong"], 0)
        self.assertEqual(self.invoke("pool", b"", "example")["groups"][1], ["D", "E"])
        path = self.invoke("notice", {"approved": {"A": 1}}, "path")["path"]
        self.assertNotIn("offerwatch_echo", path)
