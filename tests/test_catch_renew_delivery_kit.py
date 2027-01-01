"""Check the exact offline merchant export and a cold interpreter at every visit."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_delivery_kit as kit
from tools import offerwatch_renew_demo as demo


class ReturnWatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="가격 실습 ")
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.app = cls.root / kit.NAME
        cls.data = kit.package()
        cls.app.write_bytes(cls.data)

    def call(self, *args, data=b"", code=0):
        p = subprocess.run(
            [sys.executable, "-I", "-B", str(self.app), *args],
            cwd=self.root,
            capture_output=True,
            input=data,
            check=False,
            timeout=20,
        )
        self.assertEqual((p.returncode, p.stderr), (code, b""))
        self.assertEqual(list(self.root.iterdir()), [self.app])
        return p.stdout

    def test_allowlist_and_repeatable_contents(self):
        self.assertEqual(kit.package(), self.data)
        with zipfile.ZipFile(io.BytesIO(self.data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                sorted(z.namelist()),
                sorted([*kit.FILES, "__main__.py", "tools/__init__.py"]),
            )
            for name in kit.FILES:
                self.assertFalse(name.startswith(("artifacts/", "tests/", "private/")))
                self.assertEqual(z.read(name), (kit.ROOT / name).read_bytes())

    def test_small_bundle_links_to_the_correct_pages_and_agent(self):
        data = kit.bundle(self.data)
        self.assertEqual(kit.bundle(self.data), data)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 5)
            self.assertEqual(z.read(kit.NAME), self.data)
            intro = z.read("시작.ko.md").decode()
            for name, source in (
                ("renew-calendar.ko.html", "docs/renew-calendar.ko.html"),
                ("renew-display.ko.html", "docs/renew-display.ko.html"),
                ("guide.ko.md", "pilot/renew-delivery.ko.md"),
            ):
                self.assertIn(f"]({name})", intro)
                self.assertEqual(z.read(name), (kit.ROOT / source).read_bytes())

    def test_offline_page_guide_and_exact_export(self):
        self.assertEqual(
            self.call("page"), (kit.ROOT / "docs/renew-calendar.ko.html").read_bytes()
        )
        self.assertEqual(
            self.call("guide"), (kit.ROOT / "pilot/renew-delivery.ko.md").read_bytes()
        )
        for name in ("brief", "shift"):
            csv = (kit.ROOT / f"examples/renew-calendar/{name}.csv").read_bytes()
            raw = self.call("example", name)
            self.assertEqual(raw, demo.calendar.pack(csv))
            self.assertEqual(json.loads(raw)[:2], [demo.T, demo.T + 100])

    def check_report(self, out, name, sku, initial):
        self.assertTrue(out["simulation"])
        self.assertEqual((out["sample"], out["watch"]), (name, sku))
        self.assertEqual((out["sent"], out["orders"]), (0, 0))
        self.assertEqual(out["processes"], 4)
        self.assertEqual(out["sequence"], [initial, 0, 1, 0])
        self.assertEqual(
            [s["phase"] for s in out["steps"]],
            ["first", "repeat", "return", "date_edit"],
        )
        for i, step in enumerate(out["steps"]):
            self.assertEqual(step["at_ms"], i * 5000)
            receipt = step["simulated_receipt"]
            if out["sequence"][i]:
                self.assertEqual(step["check"], [sku])
                self.assertEqual(receipt["total"], 99000)
                self.assertEqual(receipt["first_ms"], demo.T + i * 5000 + 500)
                self.assertEqual(receipt["last_ms"] - receipt["first_ms"], 3100)
                self.assertLess(receipt["last_ms"], receipt["clear_ms"])
                self.assertLess(receipt["clear_ms"], demo.END)
            else:
                self.assertEqual(step["check"], [])
                self.assertIsNone(receipt)
        for key in ("registered_ms", "ticket", "scope", "cap", "ledger", "consent"):
            self.assertNotIn('"' + key + '"', json.dumps(out))

    def test_demo_is_a_complete_private_run(self):
        self.check_report(json.loads(self.call("demo")), "shift", "PEN", 1)

    def test_both_profiles_and_all_private_choices(self):
        for profile, excluded in (("brief", "BAG"), ("shift", "CUP")):
            data = self.call("example", profile)
            for sku in ("BAG", "BOX", "CUP", "PEN"):
                with self.subTest(profile=profile, sku=sku):
                    result = self.call("replay", "--watch", sku, data=data)
                    self.check_report(
                        json.loads(result), profile, sku, int(sku != excluded)
                    )

    def test_fresh_interpreters_reopen_one_private_watch(self):
        data = demo.calendar.pack(demo.source("shift"))
        with patch.object(demo.subprocess, "run", wraps=subprocess.run) as launched:
            report = demo.replay(data, "PEN")
        self.check_report(report, "shift", "PEN", 1)
        self.assertEqual(launched.call_count, 4)
        paths = set()
        for i, call in enumerate(launched.call_args_list):
            command = call.args[0]
            self.assertEqual(command[:5], [sys.executable, "-I", "-S", "-B", "-c"])
            self.assertEqual(command[-1], str(i))
            self.assertNotIn("PEN", command)
            self.assertEqual(call.kwargs["input"], data)
            paths.add(call.kwargs["cwd"])
        self.assertEqual(len(paths), 1)
        self.assertFalse(Path(paths.pop()).exists())

    def test_price_series_distinguishes_return_from_date_edit(self):
        profile = "shift"
        history = demo.source(profile)
        first = json.loads(demo.calendar.pack(history))[2]
        repeated = json.loads(demo.edition(profile, history, demo.T + 5000))[2]
        returned = json.loads(demo.edition(profile, history, demo.T + 10000))[2]
        corrected = json.loads(demo.edition(profile, history, demo.T + 15000))[2]
        self.assertEqual(repeated, first)
        self.assertEqual(corrected, returned)
        for original, renewed in zip(first, returned, strict=True):
            self.assertEqual(original[:3], renewed[:3])
            self.assertEqual(renewed[3:], [demo.T + 8000, demo.T + 8100, original[1]])
        dates = [
            json.loads(demo.snapshot(profile, demo.T + i * 5000, phase).raw)[0][
                "extensions"
            ]["offerwatch_notice"]
            for i, phase in enumerate(demo.STEPS)
        ]
        self.assertEqual(dates[:3], [dates[0]] * 3)
        self.assertEqual(dates[3], dates[0] | {"start": demo.T // 1000 + 9})

    def test_no_unapproved_watch_or_edited_data(self):
        raw = demo.calendar.pack(demo.source("brief"))
        denied = {"simulation": True, "sent": 0, "orders": 0, "status": "hold"}
        for args, body in (
            (["replay"], raw),
            (["replay", "--watch", "OTHER"], raw),
            (["replay", "--watch", "PEN"], raw + b"\n"),
            (["replay", "--watch", "PEN"], raw.replace(b"95000", b"94999", 1)),
            (["replay", "--watch", "PEN"], b"\xffprivate text"),
            (["replay", "--watch", "PEN"], b"x" * 5000),
            (["example", "../../invalid"], b""),
        ):
            self.assertEqual(json.loads(self.call(*args, data=body, code=2)), denied)

    def test_invalid_input_rejected_before_database_or_worker(self):
        raw = demo.calendar.pack(demo.source("shift"))
        with (
            patch.object(demo.delivery, "open_watch") as opening,
            patch.object(demo.subprocess, "run") as run,
        ):
            with self.assertRaises(ValueError):
                demo.replay(raw, "unknown")
            with self.assertRaises(ValueError):
                demo.replay(raw + b" ", "PEN")
        opening.assert_not_called()
        run.assert_not_called()
