"""No site, account or clock needed for the CheckEnd fare commands."""

import copy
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
from tools import offerwatch_catch_fare_cli as cli


def product(sku, identifier, unit, fee):
    extensions = {"offerwatch_notice": {"start": 1, "end": 12}}
    if fee is not None:
        extensions["offerwatch_fare"] = {"kr_guest": fee}
    return {
        "id": identifier,
        "sku": sku,
        "type": "simple",
        "on_sale": True,
        "is_in_stock": True,
        "is_purchasable": True,
        "is_password_protected": False,
        "prices": {
            "currency_code": "KRW",
            "currency_minor_unit": 0,
            "regular_price": "120000",
            "price": str(unit),
            "sale_price": str(unit),
        },
        "extensions": extensions,
    }


def sample():
    return {
        "approved": {"A": 7},
        "products": [product("A", 7, 93000, 0)],
        "now_ms": 3100,
        "consent": True,
        "fresh": True,
        "kr_single": True,
    }


def quote():
    return sample() | {
        "requested_ms": 3000,
        "observed_ms": 3050,
        "entries": {
            "A": {
                "bill": {
                    "sku": "A",
                    "unit": 93000,
                    "fee": 0,
                    "qty": 1,
                    "total": 93000,
                    "on_sale": True,
                    "stock": True,
                    "checked_ms": 2900,
                },
                "verified": {
                    "sku": "A",
                    "total": 93000,
                    "status": "verified",
                    "announced_end_ms": 11500,
                    "until_ms": 11000,
                },
                "guard": {"status": "current", "until_ms": 10800},
            }
        },
    }


class Commands(unittest.TestCase):
    def invoke(self, command, payload=b"", *args, code=0):
        raw = payload if isinstance(payload, bytes) else cli.w.encode(payload).encode()
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["CheckEnd.pyz", command, *args]),
            patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))),
            redirect_stdout(output),
        ):
            self.assertEqual(cli.main(), code)
        result = json.loads(output.getvalue())
        if code:
            self.assertEqual(result, {"status": "hold"})
        return result

    def test_demo_counts_both_directions_and_missing_hints(self):
        result = self.invoke("fare-demo")
        self.assertEqual(
            (result["simulation"], result["sent"], result["orders"]), (True, 0, 0)
        )
        for name in ("down", "up", "unknown"):
            row = result[name]
            self.assertEqual(row["initial_quotes"], 6)
            self.assertEqual(row["price_only"], {"rechecks": 0, "wrong": 3, "held": 0})
            unknown = name == "unknown"
            self.assertEqual(
                row["selective"],
                {
                    "rechecks": 6 if unknown else 3,
                    "wrong": 0,
                    "held": 6 if unknown else 0,
                },
            )

    def test_existing_commands_delegate(self):
        self.assertEqual(self.invoke("pool", b"", "example")["groups"][1], ["D", "E"])
        self.assertNotIn(
            "offerwatch_fare",
            self.invoke("notice", {"approved": {"A": 7}}, "path")["path"],
        )

    def test_standalone_package_without_workspace_imports(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder, "CheckEnd.pyz")
            app.write_bytes(kit.package())
            with zipfile.ZipFile(app) as archive:
                self.assertEqual(
                    archive.read("FARE.ko.md"), kit.FARE_GUIDE.read_bytes()
                )
                for helper in (kit.FARE_HELPER, kit.notice.HELPER):
                    self.assertEqual(archive.read(helper.name), helper.read_bytes())
            for command, data, code in (
                ("fare-demo", b"", 0),
                ("fare-path", {"approved": {"A": 7}}, 0),
                ("fare-plan", sample() | {"cap": 95000, "previous": {}}, 0),
                ("fare", quote(), 0),
                ("fare", b'{"secret":"example"}', 2),
            ):
                raw = data if isinstance(data, bytes) else cli.w.encode(data).encode()
                result = subprocess.run(
                    [sys.executable, "-I", "-B", app.name, command],
                    input=raw,
                    cwd=folder,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual((result.returncode, result.stderr), (code, b""))
                self.assertEqual(
                    json.loads(result.stdout), self.invoke(command, raw, code=code)
                )
            self.assertEqual(list(app.parent.iterdir()), [app])

    def test_path_and_scope_limits(self):
        approved = {f"X-{i}": i for i in range(1, 101)}
        path = self.invoke("fare-path", {"approved": approved})["path"]
        self.assertTrue(path.startswith("/wp-json/wc/store/v1/products?"))
        self.assertIn("per_page=100", path)
        self.assertTrue(
            path.endswith("extensions.offerwatch_notice%2Cextensions.offerwatch_fare")
        )
        for invalid in (
            {},
            approved | {"X-101": 101},
            {"A": 1, "a": 2},
            {"X": 1, "Y": 1},
            {"0": 1},
            {"A": True},
            {"A?": 2},
            {"A": 2**53},
        ):
            self.invoke("fare-path", {"approved": invalid}, code=2)

    def test_order_keeps_missing_fares_and_expensive_candidates(self):
        data = sample() | {
            "approved": {"A": 7, "B": 2, "C": 3, "D": 4, "E": 5},
            "cap": 93000,
            "previous": {
                "A": {"unit": 93000, "fee": 0},
                "C": {"unit": 89000, "fee": 4000},
                "E": {"unit": 80000, "fee": 0},
            },
        }
        data["products"].extend(
            [
                product("B", 2, 92000, 4000),
                product("C", 3, 89000, None),
                product("D", 4, 88000, 0),
            ]
        )
        output = self.invoke("fare-plan", data)
        self.assertEqual(
            output,
            {
                "order": ["D", "A", "C", "B"],
                "unknown": ["C"],
                "hold": ["E"],
                "changes": {"A": "same_amount", "C": "recheck", "E": "hold"},
            },
        )
        data["products"].reverse()
        self.assertEqual(self.invoke("fare-plan", data), output)

    def test_hundred_skus_stay_bound_to_their_own_quotes(self):
        names = {f"X-{i:03}": i for i in range(1, 101)}
        data = quote()
        entry = data["entries"].pop("A")
        data["approved"] = names
        data["products"] = []
        for sku, number in reversed(names.items()):
            fee = (0, 4000, None)[number % 3]
            data["products"].append(product(sku, number, 93000, fee))
            record = copy.deepcopy(entry)
            record["bill"]["sku"] = record["verified"]["sku"] = sku
            data["entries"][sku] = record
        checks = self.invoke("fare", data)
        self.assertEqual(len(checks), 100)
        for sku, number in names.items():
            expected = ("matched", "fare_changed", "no_fare")[number % 3]
            self.assertEqual(checks[sku]["status"], expected)
        order = self.invoke(
            "fare-plan",
            sample()
            | {
                "approved": names,
                "products": data["products"],
                "cap": 93000,
                "previous": {},
            },
        )["order"]
        self.assertEqual(
            order,
            [
                sku
                for bucket in (0, 2, 1)
                for sku, i in names.items()
                if i % 3 == bucket
            ],
        )

    def test_plan_interval_and_empty_history(self):
        data = sample() | {"cap": 100000, "previous": {}}
        for now, order in (
            (999, []),
            (1000, ["A"]),
            (7999, ["A"]),
            (8000, []),
            (12000, []),
        ):
            result = self.invoke("fare-plan", data | {"now_ms": now})
            self.assertEqual(result["order"], order)
            self.assertEqual(result["changes"], {})
        data["previous"] = {"A": {"unit": 93000, "fee": 4000}}
        self.assertEqual(self.invoke("fare-plan", data)["changes"], {"A": "recheck"})
        self.assertEqual(
            self.invoke("fare-plan", data | {"now_ms": 8000})["changes"], {"A": "hold"}
        )

    def test_review_never_reuses_changed_or_missing_fee(self):
        self.assertEqual(
            self.invoke("fare", quote())["A"],
            {
                "status": "matched",
                "sku": "A",
                "total": 93000,
                "remove_by_ms": 10800,
                "start_before_ms": 3901,
            },
        )
        for fields, status in (
            ({"products": [product("A", 7, 93000, 4000)]}, "fare_changed"),
            ({"products": [product("A", 7, 93000, None)]}, "no_fare"),
            ({"products": [product("A", 7, 91000, 0)]}, "price_changed"),
            ({"products": []}, "unavailable"),
            ({"requested_ms": 2899}, "stale"),
            ({"now_ms": 3901}, "stale"),
        ):
            self.assertEqual(
                self.invoke("fare", quote() | fields), {"A": {"status": status}}
            )
        data = quote()
        data["entries"]["A"]["guard"]["until_ms"] = data["now_ms"] + 4000
        self.assertEqual(self.invoke("fare", data), {"A": {"status": "too_late"}})

    def test_invalid_requests_do_not_return_private_records(self):
        for command, data in (
            ("fare", quote()),
            ("fare-plan", sample() | {"cap": 93000, "previous": {}}),
        ):
            for invalid in (
                {"consent": 1},
                {"kr_single": False},
                {"fresh": None},
                {"now_ms": True},
                {"unknown": "secret"},
                {"approved": {"A": 8}},
                {"products": {}},
            ):
                self.invoke(command, data | invalid, code=2)
            for fare in (
                {"kr_guest": -1},
                {"kr_guest": True},
                {"kr_guest": "0"},
                {"kr_guest": 10**11},
                {"kr_guest": 0, "url": "secret"},
                None,
            ):
                bad = copy.deepcopy(data)
                bad["products"][0]["extensions"]["offerwatch_fare"] = fare
                self.invoke(command, bad, code=2)
        for invalid in (
            {"cap": 0},
            {"cap": True},
            {"previous": []},
            {"previous": {"B": {"unit": 90000, "fee": 0}}},
            {"previous": {"A": {"unit": 90000, "fee": False}}},
        ):
            self.invoke(
                "fare-plan", sample() | {"cap": 93000, "previous": {}} | invalid, code=2
            )
        for field, fields in (
            ("guard", {"status": "cancelled"}),
            ("verified", {"total": 93001}),
            ("bill", {"qty": True}),
            ("bill", {"stock": 1}),
            ("bill", {"other": "secret"}),
        ):
            data = quote()
            data["entries"]["A"][field].update(fields)
            self.invoke("fare", data, code=2)

    def test_malformed_or_oversized_json_and_extra_arguments(self):
        for raw in (
            b"",
            b"\xff",
            b"[]",
            b'{"approved":{"A":1,"A":2}}',
            b'{"approved":{"A":1.0}}',
            b'{"approved":{"A":NaN}}',
            b'{"approved":{"A":1}}' + b" " * cli.inputs.LIMIT,
            b"[" * 1200 + b"]" * 1200,
        ):
            self.invoke("fare-path", raw, code=2)
        for command in ("fare-demo", "fare-path", "fare-plan", "fare"):
            self.invoke(command, b"", "unexpected", code=2)
        data = quote()
        data["products"][0]["other"] = "x" * (512 * 1024)
        self.invoke("fare", data, code=2)
