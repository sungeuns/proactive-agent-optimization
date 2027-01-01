"""Test the Python SDK against the released checker and synthetic fixtures."""

import importlib.util
import json
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs/spec/0.2"
CASES = json.loads((SPEC / "cases.json").read_bytes())


def wire(value):
    return json.dumps(value).encode()


class PythonSDK(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        package = Path(directory.name)
        shutil.copy(ROOT / "sdk/python/__init__.py", package)
        shutil.copy(SPEC / "offerwatch.py", package / "_core.py")
        shutil.copy(SPEC / "example.json", package)
        spec = importlib.util.spec_from_file_location(
            "_test_offerwatch_sdk", package / "__init__.py"
        )
        cls.sdk = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.sdk
        for name in (spec.name, spec.name + "._core"):
            cls.addClassCleanup(sys.modules.pop, name, None)
        spec.loader.exec_module(cls.sdk)

    def setUp(self):
        self.packet = self.sdk.example()
        self.watch = self.packet["watch"]
        self.now = self.packet["now"]
        self.hint_args = {
            "merchant": "demo",
            "sku": "Q",
            "version": 2,
            "event_id": "evt_01",
            "timestamp": "2030-01-01T00:00:00Z",
        }
        self.quote_args = {
            "merchant": "demo",
            "sku": "Q",
            "version": 2,
            "total": 700000,
            "stock": True,
            "valid_until": 1893458700,
        }
        self.hint = self.sdk.make_hint(**self.hint_args)
        self.quote = self.sdk.make_quote(**self.quote_args)

    def test_public_vectors(self):
        self.assertEqual(len(CASES), 30)
        skipped = set()
        for row in CASES:
            with self.subTest(case=row["id"]):
                p = row["packet"]
                self.assertEqual(self.sdk.check(wire(p)), row["expected"])
                if set(p) != {"hint", "quote", "watch", "now"}:
                    skipped.add(row["id"])
                    continue
                self.assertEqual(
                    self.sdk.evaluate(
                        wire(p["hint"]), wire(p["quote"]), p["watch"], p["now"]
                    ),
                    row["expected"],
                )
        self.assertEqual(skipped, {"extra-field", "no-current-quote"})

    def test_two_public_bodies_and_private_watch(self):
        for name, raw in (("hint", self.hint), ("quote", self.quote)):
            self.assertIs(type(raw), bytes)
            self.assertEqual(json.loads(raw), self.packet[name])
            self.assertEqual(
                self.sdk.validate(raw, name), {"decision": "valid", "reason": name}
            )
            for private in (
                "watch",
                "ceiling",
                "expires",
                "announced",
                "seen",
                "active",
                "now",
            ):
                self.assertNotIn(private.encode(), raw)
        self.assertEqual(
            self.sdk.evaluate(self.hint, self.quote, self.watch, self.now),
            CASES[0]["expected"],
        )
        self.assertEqual(self.packet, CASES[0]["packet"])
        self.watch["active"] = False
        self.packet["hint"]["data"]["version"] = 10
        self.assertEqual(self.sdk.example(), CASES[0]["packet"])

    def test_one_won_and_revision_floor(self):
        for amount, reason in (
            (699999, "eligible"),
            (700000, "eligible"),
            (700001, "over-budget"),
        ):
            quote = self.sdk.make_quote(**(self.quote_args | {"total": amount}))
            self.assertEqual(
                self.sdk.evaluate(self.hint, quote, self.watch, self.now)["reason"],
                reason,
            )
        self.watch["announced"] = 3
        self.assertEqual(
            self.sdk.evaluate(self.hint, self.quote, self.watch, self.now),
            {"decision": "retry", "reason": "behind"},
        )

    def test_wire_limits_and_raw_failures(self):
        sdk = self.sdk
        bad = {"decision": "reject", "reason": "json"}
        self.assertEqual(
            sdk.evaluate(
                self.hint.ljust(16384), self.quote.ljust(16384), self.watch, self.now
            ),
            CASES[0]["expected"],
        )
        for body, key in ((self.hint, b"eventId"), (self.quote, b"total")):
            duplicate = b'{"\\u%04x%s":1,' % (key[0], key[1:]) + body[1:]
            for raw in (
                duplicate,
                b"\xff" + body,
                b"\xef\xbb\xbf" + body,
                body.ljust(16385),
                body.replace(b'"version":2', b'"version":2e0'),
                body + b',"now":1',
                bytearray(body),
                body.decode(),
                None,
            ):
                with self.subTest(raw=type(raw)):
                    self.assertEqual(sdk.validate(raw, "hint"), bad)
                    self.assertEqual(
                        sdk.evaluate(raw, self.quote, self.watch, self.now), bad
                    )
                    self.assertEqual(
                        sdk.evaluate(self.hint, raw, self.watch, self.now), bad
                    )
        with self.assertRaises(ValueError):
            sdk.validate(self.hint, "watch")

    def test_mixed_failure_order(self):
        for hint, quote, now, reason in (
            (b"{}", b"!", False, "json"),
            (b"!", b"{}", 0, "json"),
            (b"{}", b"{}", 2**53, "packet"),
            (self.hint, b"{}", True, "packet"),
            (b"{}", b"{}", self.now, "hint"),
            (self.hint, b"{}", self.now, "quote"),
            (self.hint, self.quote, self.now, "watch"),
        ):
            self.assertEqual(
                self.sdk.evaluate(hint, quote, {}, now),
                {"decision": "reject", "reason": reason},
            )

    def test_private_fields_and_types_cannot_be_coerced(self):
        class Alias(str):
            pass

        class Number(int):
            pass

        class CustomDict(dict):
            pass

        class CustomBytes(bytes):
            def decode(self, *a, **kw):
                raise AssertionError("unexpected conversion")

        for changes in (
            {"merchant": Alias("demo")},
            {"seen": Number(1)},
            {"active": 1},
            {"duplicate": None},
            {"ceiling": 2**53},
            {"expires": 1.9},
            {"now": self.now},
        ):
            watch = self.watch | changes
            self.assertEqual(
                self.sdk.evaluate(self.hint, self.quote, watch, self.now)["reason"],
                "watch",
            )
        self.assertEqual(
            self.sdk.evaluate(self.hint, self.quote, CustomDict(self.watch), self.now)[
                "reason"
            ],
            "watch",
        )
        self.assertEqual(
            self.sdk.check(CustomBytes(wire(self.packet)))["reason"], "json"
        )
        self.assertEqual(
            self.sdk.validate(CustomBytes(self.hint), "hint")["reason"], "json"
        )
        for maker, original, extra in (
            (
                self.sdk.make_hint,
                self.hint_args,
                [{"event_id": "."}, {"timestamp": "2030-02-29T00:00:00Z"}],
            ),
            (
                self.sdk.make_quote,
                self.quote_args,
                [
                    {"total": True},
                    {"valid_until": 2**53},
                    {"stock": 1},
                    {"total": -1},
                    {"total": 1.5},
                ],
            ),
        ):
            for changes in [
                *extra,
                {"merchant": Alias("demo")},
                {"version": Number(2)},
                {"version": True},
                {"sku": ".."},
                {"sku": "private value"},
                {"watch": self.watch},
            ]:
                with self.subTest(maker=maker.__name__, key=list(changes)):
                    with self.assertRaises((TypeError, ValueError)) as error:
                        maker(**(original | changes))
                    self.assertNotIn("private value", str(error.exception))
                    self.assertNotIn("700000", str(error.exception))
