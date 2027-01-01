"""Offline examples for regular-price history and the CheckEnd package."""

import io
import json
import subprocess
import sys
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import catch_batch_kit as kit
from tools import offerwatch_catch_renew_cli as cli


class RenewCommand(unittest.TestCase):
    def invoke(self, command, data=b"", *args, code=0):
        raw = data if isinstance(data, bytes) else cli.w.encode(data).encode()
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["CheckEnd.pyz", command, *args]),
            patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))),
            redirect_stdout(output),
            redirect_stderr(errors),
        ):
            self.assertEqual(cli.main(), code)
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        value = json.loads(output.getvalue())
        if code:
            self.assertEqual(value, {"status": "hold"})
        return value

    def test_same_price_and_cart_total_but_different_histories(self):
        demo = self.invoke("renew-demo")
        self.assertEqual(
            demo,
            {
                "simulation": True,
                "orders": 0,
                "sent": 0,
                "start_date_only": ["WX-1", "WX-3"],
                "missing_middle": ["WX-1", "WX-2"],
                "plan": {
                    "check": ["WX-1", "WX-2", "WX-4"],
                    "deferred": [],
                    "reasons": {
                        "WX-3": "unconfirmed",
                        "WX-5": "no_new_evidence",
                        "WX-6": "no_new_evidence",
                    },
                },
                "matched_totals": {"WX-1": 99000, "WX-2": 99000, "WX-4": 99000},
            },
        )
        sample = self.invoke("renew-example")
        self.assertEqual(self.invoke("renew-plan", sample), demo["plan"])
        self.assertEqual(self.invoke("renew-example"), sample)
        self.assertNotIn("offerwatch_echo", cli.w.encode(sample))
        for row in sample["products"]:
            self.assertEqual(row["prices"]["price"], "95000")
            self.assertEqual(row["extensions"]["offerwatch_fare"]["kr_guest"], 4000)

    def test_saved_file_only_plans_checks_and_never_supplies_a_read(self):
        data = cli.example()
        data["limit"] = 1
        with (
            patch.object(cli.renew, "read") as read,
            patch.object(cli.renew, "review") as review,
        ):
            result = self.invoke("renew-plan", data)
            read.assert_not_called()
            review.assert_not_called()
        self.assertEqual(result["check"], ["WX-1"])
        self.assertEqual(result["deferred"], ["WX-2", "WX-4"])
        self.assertEqual(set(result), {"check", "deferred", "reasons"})

    def test_demo_rejects_missing_response_or_failed_checkout_comparison(self):
        with patch.object(cli.renew, "read", return_value=None):
            self.invoke("renew-demo", code=2)
        with patch.object(cli.renew, "review", return_value={}):
            self.invoke("renew-demo", code=2)
        with patch.object(cli.renew, "review", side_effect=OSError("private")):
            self.invoke("renew-demo", code=2)

    def test_observation_must_fall_strictly_after_registration_and_last_show(self):
        data = cli.example()
        data["watches"]["WX-1"]["registered_ms"] = 3100
        data["watches"]["WX-2"]["last_shown_ms"] = 3101
        data["watches"]["WX-4"]["last_shown_ms"] = 3099
        self.assertEqual(self.invoke("renew-plan", data)["check"], ["WX-4"])
        data["products"][3]["extensions"][cli.renew.EXT].update(
            from_ms=4750, to_ms=data["requested_ms"]
        )
        result = self.invoke("renew-plan", data)
        self.assertEqual(result["check"], [])
        self.assertEqual(result["reasons"]["WX-4"], "inconsistent")

    def test_no_discount_evidence_when_sold_out_over_cap_or_equal_to_old_price(self):
        data = cli.example()
        data["products"][0]["is_in_stock"] = False
        data["watches"]["WX-2"]["cap"] = 98999
        data["products"][3]["extensions"][cli.renew.EXT]["unit"] = 95000
        result = self.invoke("renew-plan", data)
        self.assertEqual(result["check"], [])
        self.assertEqual(result["reasons"]["WX-1"], "hold")
        self.assertEqual(result["reasons"]["WX-2"], "hold")
        self.assertEqual(result["reasons"]["WX-4"], "inconsistent")

    def test_up_to_100_watches_sorted_by_end_then_total_then_sku(self):
        data = cli.example()
        template = data["products"][0]
        data.update(approved={}, watches={}, products=[], limit=2)
        for i in range(100, 0, -1):
            sku = f"S{i:03d}"
            row = deepcopy(template)
            row.update(id=i, sku=sku)
            row["extensions"][cli.renew.EXT]["id"] = i
            data["approved"][sku] = i
            data["watches"][sku] = {
                "registered_ms": 2000,
                "last_shown_ms": None,
                "cap": 100000,
            }
            data["products"].append(row)
        data["products"][0]["extensions"]["offerwatch_notice"]["end"] = 18
        data["products"][1]["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        result = self.invoke("renew-plan", data)
        self.assertEqual(result["check"], ["S100", "S099"])
        self.assertEqual(result["deferred"], [f"S{i:03d}" for i in range(1, 99)])
        data["watches"]["new"] = data["watches"]["S001"]
        data["approved"]["new"] = 101
        self.invoke("renew-plan", data, code=2)

    def test_invalid_or_private_extra_fields_in_observation(self):
        for update in (
            {"id": 2},
            {"unit": True},
            {"from_ms": 3200},
            {"to_ms": 4101},
            {"watch": "private"},
            {"last_shown_ms": 1000},
        ):
            with self.subTest(update=update):
                data = cli.example()
                data["products"][0]["extensions"][cli.renew.EXT].update(update)
                self.invoke("renew-plan", data, code=2)

    def test_invalid_consent_or_input_has_no_partial_results(self):
        data = cli.example()
        raw = cli.w.encode(data).encode()
        for invalid in (
            data | {"consent": 1},
            data | {"kr_single": False},
            data | {"now_ms": data["requested_ms"] + 1001},
            data | {"limit": True},
            data | {"origin_current": True},
            data | {"watches": {}},
            b'{"limit":6,' + raw[1:],
            raw.replace(b'"cap":100000', b'"cap":100000.0', 1),
            raw + b" " * (cli.inputs.LIMIT - len(raw) + 1),
            b"\xff",
            b"[]",
        ):
            self.invoke("renew-plan", invalid, code=2)
        for name in cli.COMMANDS:
            self.invoke(name, b"", "--send", code=2)

    def test_previous_commands_keep_their_arguments(self):
        for args in (
            [],
            ["seen-demo"],
            ["echo-plan"],
            ["fare-demo"],
            ["notice", "demo"],
        ):
            with (
                patch.object(sys, "argv", ["CheckEnd.pyz", *args]),
                patch.object(cli.original, "main", return_value=8) as run,
            ):
                self.assertEqual(cli.main(), 8)
                run.assert_called_once_with()
                self.assertEqual(sys.argv[1:], args)

    def test_installed_zipapp_and_merchant_helper(self):
        with TemporaryDirectory() as folder:
            app = Path(folder, "CheckEnd.pyz")
            app.write_bytes(kit.package())
            with zipfile.ZipFile(app) as archive:
                for filename, source in (
                    ("RENEW.ko.md", "pilot/catch-renew.ko.md"),
                    ("offerwatch_catch_renew.php", "tools/offerwatch_catch_renew.php"),
                ):
                    self.assertEqual(
                        archive.read(filename), (kit.ROOT / source).read_bytes()
                    )

            def run(name, raw=b"", code=0):
                p = subprocess.run(
                    [sys.executable, "-I", "-B", app.name, name],
                    cwd=folder,
                    input=raw,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual((p.returncode, p.stderr), (code, b""))
                return p.stdout

            sample = run("renew-example")
            demo = json.loads(run("renew-demo"))
            self.assertEqual(demo, self.invoke("renew-demo"))
            self.assertEqual(json.loads(run("renew-plan", sample)), demo["plan"])
            self.assertEqual(
                json.loads(run("renew-plan", b"{}", 2)), {"status": "hold"}
            )
            self.assertEqual(json.loads(run("seen-demo")), cli.original.demo())
            self.assertEqual(list(app.parent.iterdir()), [app])
