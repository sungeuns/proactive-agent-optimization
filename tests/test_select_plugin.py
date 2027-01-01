"""Offline PHP, real WP hook ordering, actual Sprint and Next callbacks, synthetic Woo data."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from optional.woo import runtime

FIXTURE = runtime.ROOT / "optional/select_plugin_test.php"
HEADER = "X-OfferWatch-Packing"
EXT = "offerwatch-packing"
NONCE = "a" * 32


class SelectPlugin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, php = runtime.binaries()
        archive = runtime.LAB / "wordpress.zip"
        if not archive.exists() or not shutil.which(str(php[0])):
            raise unittest.SkipTest("Local Woo WordPress archive and PHP CLI required")
        cls.dest = Path(
            cls.enterClassContext(
                tempfile.TemporaryDirectory(prefix="ow-select-", dir="/tmp")
            )
        )
        cls.env = runtime.cli_env(cls.dest, base)
        cls.command = php + [
            "-d",
            "allow_url_fopen=0",
            "-d",
            "sendmail_path=/bin/false",
            FIXTURE,
        ]
        if (
            hashlib.sha256(archive.read_bytes()).hexdigest()
            != runtime.PACKAGES[archive.name]
        ):
            raise ValueError("Unexpected WordPress archive")
        with ZipFile(archive) as z:
            for name in (
                "plugin.php",
                "class-wp-hook.php",
                "class-wp-filter-sentinel.php",
                "class-wp-http-response.php",
                "rest-api/class-wp-rest-request.php",
                "rest-api/class-wp-rest-response.php",
                "class-wp-error.php",
            ):
                (cls.dest / Path(name).name).write_bytes(
                    z.read("wordpress/wp-includes/" + name)
                )

    def run_case(self, **case):
        result = subprocess.run(
            self.command,
            env=self.env,
            cwd=self.dest,
            input=json.dumps(case).encode(),
            capture_output=True,
            check=False,
            timeout=8,
        )
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode())
        self.assertFalse(result.stderr, result.stderr.decode())
        data = json.loads(result.stdout)
        self.assertFalse(data["remaining"])
        return data

    def blocked(self, **case):
        data = self.run_case(**case)
        self.assertNotIn(HEADER, data["headers"])
        self.assertFalse(data["reads"])
        self.assertFalse(data["fees"])
        if isinstance(data["data"], dict) and isinstance(
            data["data"].get("extensions"), dict
        ):
            self.assertNotIn(EXT, data["data"]["extensions"])

    def test_update_customer_preserves_cart_and_guest_scope(self):
        got = self.run_case()
        self.assertEqual(got["reads"], [11, 12, 13])
        self.assertEqual(got["fees"], [11, 12])
        self.assertEqual(
            got["headers"],
            {
                HEADER: NONCE,
                "Cart-Token": "returned",
                "Cache-Control": "private, no-store",
                "Vary": "Origin, " + HEADER,
            },
        )
        ext = got["data"]["extensions"]
        self.assertEqual(ext["other"], {"kept": True})
        offers = ext[EXT]["offers"]
        self.assertEqual(
            [(x["product"], x["packing"]) for x in offers], [(11, 2200), (12, 0)]
        )
        self.assertEqual(
            set(offers[0]),
            {
                "product",
                "sku",
                "unit",
                "instance",
                "regular_at",
                "end",
                "read",
                "packing",
            },
        )
        self.assertEqual(got["data"]["totals"], {"total_price": "0"})
        self.assertEqual((got["price_filters"], got["blocks"]), (1, 1))

    def test_sprint_runs_first_on_get(self):
        got = self.run_case(method="GET")
        self.assertEqual(got["headers"]["X-OfferWatch-Rates"], NONCE)
        self.assertEqual(got["headers"][HEADER], NONCE)
        self.assertEqual(got["headers"]["Vary"], "Origin, " + HEADER)
        self.assertEqual(got["reads"], [11, 12, 13])

    def test_ordinary_cart_products_and_extra_routes_do_not_read_fees(self):
        for overrides in [
            {"no_key": True},
            {"no_token": True},
            {"method": "GET", "no_key": True},
            {"method": "GET", "route": "/wc/store/v1/products"},
            {"method": "GET", "route": "/wc/store/v1/cart/update-customer"},
            {"method": "POST", "route": "/wc/store/v1/cart"},
            {"method": "POST", "route": "/wc/store/v1/cart/add-item"},
            {"method": "HEAD", "route": "/wc/store/v1/cart"},
            {"query": {"_fields": "extensions"}},
            {"query": {"X-OfferWatch-Packing": NONCE}},
            {"no_key": True, "query": {"X-OfferWatch-Packing": NONCE}},
        ]:
            with self.subTest(overrides=overrides):
                self.blocked(**overrides)

    def test_single_strict_header_token_and_matching_rates(self):
        for overrides in [
            {"duplicate": HEADER},
            {"duplicate": "CART-TOKEN"},
            {"token": ""},
            {"token": "a,b"},
            {"method": "GET", "duplicate": "X-OfferWatch-Check"},
            {"method": "GET", "no_check": True},
            {"method": "GET", "check": "b" * 32},
            {"method": "GET", "no_rates": True},
            {"method": "GET", "missing_sprint": True},
            {
                "method": "GET",
                "no_rates": True,
                "headers": {"X-OfferWatch-Rates": "b" * 32},
            },
            *(
                {"nonce": s}
                for s in (
                    "",
                    NONCE + "0",
                    NONCE + "\n",
                    NONCE[:-1],
                    NONCE.upper(),
                    "g" * 32,
                    "0" * 31 + " ",
                )
            ),
        ]:
            with self.subTest(overrides=overrides):
                self.blocked(**overrides)

    def test_missing_activation_or_bad_group(self):
        for overrides in [
            {"env": "production"},
            {"multi": True},
            {"user": 1},
            {"late_user": 1},
            {"disabled": True},
            {"legacy": True},
            {"missing_next": True},
            *(
                {"ids": ids}
                for ids in (
                    [],
                    [11, 11],
                    [11, 0],
                    [11, True],
                    ["11"],
                    list(range(1, 12)),
                    {"key": 11},
                )
            ),
        ]:
            with self.subTest(overrides=overrides):
                self.blocked(**overrides)

    def test_wp_error_noncart_and_preemption(self):
        for overrides in [
            {"preempt": False},
            {"error": True},
            {"malformed": True},
            {"status": 201},
            {"status": 302},
            {"status": 400},
            {"status": 503},
            {"replace": "c" * 32},
            {"data": {"errors": [{"code": "unavailable"}]}},
            {"data": {"items": "invalid"}},
            {"data": {"extensions": False}},
            {"data": {"totals": None}},
            {"data": {"totals": "bad"}},
        ]:
            with self.subTest(overrides=overrides):
                self.blocked(**overrides)

    def test_vary_preserves_other_case_and_no_duplicates(self):
        for raw, expected in [
            ("Origin, Accept-Encoding", "Origin, Accept-Encoding, " + HEADER),
            ("Origin, x-offerwatch-packing", "Origin, x-offerwatch-packing"),
            ("", HEADER),
        ]:
            got = self.run_case(
                headers={"vary": raw, "cache-control": "public", "Retained": "yes"}
            )
            self.assertEqual(
                got["headers"],
                {
                    HEADER: NONCE,
                    "Cache-Control": "private, no-store",
                    "Vary": expected,
                    "Retained": "yes",
                },
            )

    def test_do_not_replace_existing_namespace_or_response_marker(self):
        got = self.run_case(data={"extensions": {EXT: {"other": True}}})
        self.assertEqual(got["data"]["extensions"][EXT], {"other": True})
        self.assertNotIn(HEADER, got["headers"])
        self.assertFalse(got["reads"])
        got = self.run_case(headers={HEADER: "already"})
        self.assertEqual(got["headers"], {HEADER: "already"})
        self.assertFalse(got["reads"])

    def test_offers_require_next_evidence_and_integer_krw(self):
        for fee in (None, True, -1, 1.5, "2200", 10**12):
            with self.subTest(fee=fee):
                got = self.run_case(
                    fees={11: fee, 12: 10**12 - 1}, ids=[99, 13, 11, 12]
                )
                self.assertEqual(got["fees"], [11])
                self.assertNotIn(EXT, got["data"]["extensions"])
                self.assertNotIn(HEADER, got["headers"])
        got = self.run_case(fees={11: 0, 12: 10**12 - 1})
        self.assertEqual(
            [x["packing"] for x in got["data"]["extensions"][EXT]["offers"]],
            [0, 10**12 - 1],
        )
        # Never emit a partial panel when a later offer has an unknown fee.
        self.assertNotIn(HEADER, self.run_case(fees={11: 0})["headers"])
        got = self.run_case(next=[12], fees={11: 2200, 12: 0})
        self.assertEqual(got["fees"], [12])
        self.assertEqual(
            [x["product"] for x in got["data"]["extensions"][EXT]["offers"]], [12]
        )
        self.assertNotIn(EXT, self.run_case(no_fee=True)["data"]["extensions"])

    def test_fee_failure_does_not_leak_partial_data(self):
        got = self.run_case(throws=True)
        self.assertNotIn(HEADER, got["headers"])
        self.assertNotIn(EXT, got["data"]["extensions"])
        self.assertEqual(got["data"]["items"], [])

    def test_nested_duplicate_and_same_process_replay_do_not_borrow_grant(self):
        got = self.run_case(nested=True, again_before=True, repeat=True)
        self.assertEqual(got["reads"], [11, 12, 13])
        self.assertEqual(got["fees"], [11, 12])
        self.assertEqual(got["headers"][HEADER], NONCE)
        self.assertNotIn(HEADER, got["nested"])
        self.assertNotIn(HEADER, got["repeat"])
