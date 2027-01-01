"""Recorded PriceBuddy contract plus synthetic counterexamples, without a service."""

import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from tools import lantern_bridge_import as app

IDS = {"product": 1, "owner": 1, "store": 1, "url_id": 1}
AT = "2026-12-10 00:00:50"


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.record = json.loads(app.SAMPLE.read_bytes())
        self.product = self.record["data"]
        self.entry = self.product["price_cache"][0]
        # Only test data has explicit stock and the independent observation clock.
        self.entry["availability"] = "in_stock"

    def diagnose(self, **params):
        options = IDS | {"observed_at": AT} | params
        result = app.inspect(json.dumps(self.record).encode(), **options)
        self.assertIs(result["origin_verified"], False)
        self.assertIs(result["display_authorized"], False)
        return result

    def test_fixture(self):
        result = app.inspect(app.SAMPLE.read_bytes(), **IDS)
        self.assertEqual(
            result,
            {
                "saved_price_vs_target": "at_or_below",
                "decision": "hold",
                "reasons": ["unconfirmed_stock", "age_unknown"],
                "origin_verified": False,
                "display_authorized": False,
            },
        )
        result = app.inspect(app.SAMPLE.read_bytes(), observed_at=AT, **IDS)
        self.assertEqual(result["reasons"], ["unconfirmed_stock"])

    def test_price_does_not_override_stock_failure_or_age(self):
        for price, status, failed, age in itertools.product(
            (9499, 9500, 9501),
            (
                None,
                "in_stock",
                "out_of_stock",
                "special_order",
                "pre_order",
                "back_order",
                "discontinued",
            ),
            (False, True),
            (29, 30),
        ):
            with self.subTest(price=price, status=status, failed=failed, age=age):
                self.entry.update(
                    price=price,
                    unit_price=price,
                    availability=status,
                    check_failed=failed,
                )
                result = self.diagnose(max_age=age)
                expected = "review_privately" if price <= 9500 else "wait"
                if failed or status != "in_stock" or age < 30:
                    expected = "hold"
                self.assertEqual(result["decision"], expected)
                if failed:
                    self.assertEqual(result["saved_price_vs_target"], "not_compared")

    def test_owner_listing_and_store(self):
        for field in IDS:
            for bad in (True, 0, 2, 1.0, "1", None):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    self.diagnose(**{field: bad})
        for target, field in [
            (self.product, "id"),
            (self.product, "user_id"),
            (self.entry, "url_id"),
            (self.entry, "store_id"),
        ]:
            for bad in (True, 2, 1.0, "1", None):
                target[field] = bad
                with self.assertRaises(ValueError):
                    self.diagnose()
            target[field] = 1
        other = deepcopy(self.entry)
        other.update(url_id=2, price=5, unit_price=5, is_current=True)
        self.entry.update(price=9600, unit_price=9600, is_current=True)
        self.product.update(current_price=5, price_cache=[other, self.entry])
        self.assertEqual(self.diagnose()["decision"], "wait")
        self.assertEqual(self.diagnose(url_id=2)["decision"], "review_privately")
        other["url_id"] = 1
        with self.assertRaises(ValueError):
            self.diagnose()

    def test_unsupported_and_inactive(self):
        for item, fields, reason in [
            (self.product, {"paused": True}, "inactive"),
            (self.product, {"status": "a"}, "inactive"),
            (self.product, {"notify_price": None}, "no_fixed_target"),
            (self.product, {"notify_price": 0}, "no_fixed_target"),
            (self.product, {"notify_percent": 5}, "other_alert_rules"),
            (self.product, {"notify_in_stock": True}, "other_alert_rules"),
            (self.product, {"notify_on_change": True}, "other_alert_rules"),
            (self.product, {"ignore_price_below": 9100}, "outside_range"),
            (self.product, {"ignore_price_above": 8800}, "outside_range"),
            (self.entry, {"check_reason": "price_above_range"}, "failed_check"),
            (self.entry, {"currency": "USD"}, "currency"),
            (self.entry, {"original_currency": "USD"}, "currency"),
            (self.entry, {"exchange_rate": 1}, "currency"),
            (self.entry, {"price_factor": 2}, "unit_basis"),
            (self.entry, {"price_factor": True}, "unit_basis"),
            (self.entry, {"unit_of_measure": "kg"}, "unit_basis"),
            (self.entry, {"variant": "Red"}, "variant"),
            (self.entry, {"price_breakdown": {"shipping": 1000}}, "adjustments"),
            (self.entry, {"unit_price": 1}, "ambiguous_price"),
            (self.entry, {"price": 0, "unit_price": 0}, "ambiguous_price"),
            (self.entry, {"last_scrape": None}, "missing_clock"),
            (self.entry, {"last_scrape": "2026-12-09 23:00:20"}, "old_record"),
            (self.entry, {"last_checked": "2026-12-09 23:00:20"}, "old_record"),
            (self.entry, {"last_scrape": "2026-12-10 00:00:51"}, "future_clock"),
        ]:
            with self.subTest(fields=fields):
                saved = item.copy()
                item.update(fields)
                result = self.diagnose()
                self.assertEqual(result["decision"], "hold")
                self.assertIn(reason, result["reasons"])
                item.clear()
                item.update(saved)

    def test_untrusted_json(self):
        raw = json.dumps(self.record).encode()
        for broken in (
            raw.replace(b'"price": 9000', b'"price": 1, "price": 9000'),
            raw.replace(b'"paused": false', b'"paused": true, "paused": false'),
            raw.replace(b'"price": 9000', b'"price": 9000.00000000000001'),
            raw.replace(b'"notes": null', b'"notes": NaN'),
        ):
            self.assertNotEqual(raw, broken)
            with self.assertRaises(ValueError):
                app.inspect(broken, **IDS)
        for bad in (
            b'{"data":{},"data":{}}',
            b'{"x":NaN}',
            b'{"x":-Infinity}',
            b"[]",
            b'{"data":null}',
            b"\xff",
            b" " * (app.MAX_BYTES + 1),
        ):
            with self.assertRaises(ValueError):
                app.inspect(bad, **IDS)
        for bad in ("2026-02-29 00:00:01", "2026-12-10T00:00:50Z", "2026-12-10"):
            with self.assertRaises(ValueError):
                self.diagnose(observed_at=bad)
        for field in (
            "price",
            "availability",
            "currency",
            "last_scrape",
            "check_failed",
            "check_reason",
            "price_breakdown",
        ):
            value = self.entry.pop(field)
            with self.assertRaises(ValueError):
                self.diagnose()
            self.entry[field] = value
        for bad in (True, -5, 9000.01, "1.0e2", "9,000", "9000.0000000000000001"):
            self.entry["price"] = bad
            with self.assertRaises(ValueError):
                self.diagnose()
        self.entry.update(price="9000.00", unit_price=9000.0)
        self.product["notify_price"] = "9000.0"
        self.assertEqual(self.diagnose()["decision"], "review_privately")

    def test_cli_does_not_print_private_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret = "do-not-return"
            file = Path(tmp) / secret
            self.product.update(title=secret, notes=secret, user_id=782182)
            self.entry.update(
                store_name=secret, url="https://example.invalid/" + secret
            )
            saved = json.dumps(self.record).encode()
            file.write_bytes(saved)
            flags = [
                "--owner",
                "782182",
                "--store",
                "1",
                "--product",
                "1",
                "--url-id",
                "1",
            ]
            for args, code in [
                ([], 0),
                ([str(file), *flags, "--observed-at", AT], 0),
                ([str(file)], 2),
                ([str(file), *flags, "--url-id", "1"], 2),
                ([str(file), *flags, "--max-age", "300"], 2),
                ([str(file), *flags, "--owner", secret], 2),
                ([str(file), *flags, "--observed-at", secret], 2),
            ]:
                reply = subprocess.run(
                    [sys.executable, "-B", "-I", app.__file__, *args],
                    cwd=tmp,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(code, reply.returncode)
                for marker in (
                    secret,
                    "example.invalid",
                    "782182",
                    "9500",
                    "9000",
                    str(file),
                ):
                    self.assertNotIn(marker.encode(), reply.stdout + reply.stderr)
                self.assertEqual(file.read_bytes(), saved)
                if code:
                    self.assertEqual(reply.stdout, b"")
                else:
                    self.assertFalse(json.loads(reply.stdout)["display_authorized"])
