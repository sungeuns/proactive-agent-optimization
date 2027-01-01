"""Exercise offline Settle with real WP hooks, Select and Sprint in a clean PHP process."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from optional.woo import runtime

KEY = "offerwatch-settle"
PANEL = "offerwatch-packing"
NOW = 1700000000000
START = ["before", [11, 12], None]
FINISH = ["after", [11, 12], None]
FEES = [["fee", 11], ["fee", 12]]


class SettleHook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, php = runtime.binaries()
        archive = runtime.LAB / "wordpress.zip"
        if not archive.exists() or not shutil.which(str(php[0])):
            raise unittest.SkipTest("Local WordPress archive and PHP CLI required")
        cls.dest = Path(
            cls.enterClassContext(
                tempfile.TemporaryDirectory(prefix="ow-settle-hook-", dir="/tmp")
            )
        )
        cls.env = runtime.cli_env(cls.dest, base)
        cls.command = php + [
            "-d",
            "allow_url_fopen=0",
            "-d",
            "sendmail_path=/bin/false",
            runtime.HERE / "settle_hook.php",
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

    def probe(self, **case):
        process = subprocess.run(
            self.command,
            cwd=self.dest,
            env=self.env,
            input=json.dumps(case).encode(),
            capture_output=True,
            timeout=8,
            check=False,
        )
        self.assertEqual(
            process.returncode, 0, (process.stdout + process.stderr).decode()
        )
        self.assertFalse(process.stderr, process.stderr.decode())
        result = json.loads(process.stdout)
        self.assertFalse(result["remaining"])
        return result

    def test_public_group_bound_by_id_in_response_order(self):
        for mode in ("data", "guard", "html"):
            with self.subTest(mode=mode):
                got = self.probe(
                    list=True,
                    mode=mode,
                    after={11: NOW + 476},
                    nested=True,
                    query={"include": "11,12", "per_page": 2},
                )
                self.assertEqual(got["log"], [FINISH])
                self.assertEqual(got["headers"], [])
                expected = got["nested"]
                self.assertEqual([item["id"] for item in expected], [12, 11])
                self.assertNotIn(KEY, expected[1]["extensions"])
                if mode == "html":
                    expected[1]["price_html"] = (
                        'A<small class="ow-settle">포장비 변경까지 약 476밀리초</small>'
                    )
                else:
                    expected[1]["extensions"][KEY] = {"wait_ms": 476}
                self.assertEqual(got["body"], expected)

    def test_overdue_edits_still_pending_and_estimates_capped(self):
        got = self.probe(list=True, after={11: 1, 12: 9999999999999})
        self.assertEqual(
            [p["extensions"][KEY] for p in got["body"]],
            [{"wait_ms": 1501}, {"wait_ms": 1}],
        )
        self.assertIs(got["body"][0]["extensions"]["kept"], True)

    def test_public_response_is_all_or_nothing(self):
        first = {"id": 11, "extensions": {"kept": 1}, "price_html": "A"}
        for mode, body in [
            ("data", [first]),
            ("data", [first, first]),
            ("data", [first, {"id": 99}]),
            ("data", [first, {"id": "12", "extensions": {"other": 1}}]),
            ("data", [first, {"id": 12, "extensions": None}]),
            ("data", [first, {"id": 12, "extensions": {KEY: None}}]),
            ("data", {"bad": first}),
            ("html", [first, {"id": 12}]),
            ("html", [first, {"id": 12, "price_html": "ow-settle"}]),
        ]:
            with self.subTest(body=body):
                got = self.probe(
                    list=True, mode=mode, body=body, after={11: NOW, 12: NOW}
                )
                self.assertEqual(got["body"], body)

    def test_guard_order_and_read_both_ends_even_when_pending(self):
        for before, after, clear in [
            ([], [], True),
            ({11: NOW}, [], False),
            ([], {12: 1}, False),
            ({12: 1}, {11: NOW}, False),
            ("throw", [], False),
            ([], None, False),
        ]:
            with self.subTest(before=before, after=after):
                got = self.probe(before=before, after=after, nested=True)
                self.assertEqual(got["log"], [START, *FEES, FINISH])
                self.assertEqual(got["nested"]["extensions"], {"kept": True})
                self.assertEqual(got["headers"]["X-OfferWatch-Rates"], "d" * 32)
                self.assertEqual(got["headers"]["X-OfferWatch-Packing"], "d" * 32)
                ext = got["body"]["extensions"]
                self.assertEqual(ext[KEY], {"clear": clear})
                self.assertEqual(
                    ext[PANEL]["offers"],
                    [{"product": 11, "packing": 0}, {"product": 12, "packing": 0}],
                )
                self.assertEqual(got["body"]["totals"], {"total_price": "100000"})

    def test_frozen_counter_hides_an_edit_between_samples(self):
        unchanged = self.probe()
        edited = self.probe(interleaved=2200, freeze=True)
        self.assertEqual(
            edited["log"],
            [START, *FEES, ["start", 11], ["committed", 11, 2200], FINISH],
        )
        self.assertEqual(edited["body"], unchanged["body"])
        self.assertEqual(edited["headers"], unchanged["headers"])
        ext = edited["body"]["extensions"]
        self.assertEqual(ext[KEY], {"clear": True})
        self.assertEqual(ext[PANEL]["offers"][0]["packing"], 0)

    def test_completed_edit_invalidates_panel_and_counter_is_private(self):
        for fee in (0, 2200):
            result = self.probe(interleaved=fee)
            self.assertEqual(result["body"]["extensions"][KEY], {"clear": False})
            self.assertNotIn("_rev", str(result))
        for rev in (True, 0, -1, "1", 2, None):
            ext = self.probe(after={"_rev": rev})["body"]["extensions"]
            self.assertEqual(ext[KEY], {"clear": False})
        self.assertEqual(
            self.probe(before={"_rev": 3}, after={"_rev": 2})["body"]["extensions"][
                KEY
            ],
            {"clear": False},
        )
        self.assertNotIn("_rev", str(self.probe(list=True, after={11: NOW + 150})))

    def test_missing_or_invalid_snapshot_never_proves_clear(self):
        for config in [
            {"no_provider": True},
            {"unversioned": True},
            *(
                {"after": v}
                for v in [
                    "throw",
                    False,
                    {11: False},
                    {11: 1.2},
                    {11: "1"},
                    {11: 0},
                    {11: 10**13},
                    {11: 1, 99: NOW},
                    {11: 1, 12: 1, 13: 1},
                ]
            ),
        ]:
            with self.subTest(config=config):
                cart = self.probe(**config)
                self.assertEqual(cart["body"]["extensions"][KEY], {"clear": False})
                public = self.probe(list=True, **config)
                self.assertNotIn(KEY, str(public["body"]))

    def test_authorization_and_activation_checked_at_both_ends(self):
        for config in [
            {"off": True},
            {"mode": "invalid"},
            {"no_select": True},
            {"env": "production"},
            {"multi": True},
            {"user": 1},
            {"late_user": 1},
            {"ids": [11, 11]},
            {"ids": [11, "12"]},
            {"preempt": False},
            {"method": "HEAD"},
            {"route": "/wc/store/v1/products/11"},
        ]:
            with self.subTest(config=config):
                for public in (True, False):
                    got = self.probe(list=public, after={11: NOW}, **config)
                    self.assertNotIn(KEY, str(got["body"]))
                    self.assertNotIn(FINISH, got["log"])

    def test_only_checked_get_with_intact_select_response(self):
        for config in [
            {"mode": "data"},
            {"mode": "html"},
            {"query": {"_fields": "extensions"}},
            {"method": "POST", "route": "/wc/store/v1/cart/update-customer"},
            {"no_rates": True},
            {"check": "e" * 32},
            {"fee": -1},
            {"error": True},
            {"status": 409},
            {"extensions": {PANEL: {"offers": []}}},
            *(
                {"tamper": value}
                for value in [
                    "offers",
                    "duplicate",
                    "X-OfferWatch-Packing",
                    "X-OfferWatch-Rates",
                ]
            ),
        ]:
            with self.subTest(config=config):
                got = self.probe(**config)
                self.assertNotIn(KEY, str(got["body"]))
                self.assertNotIn(FINISH, got["log"])
                if "tamper" in config:
                    self.assertEqual(got["log"], [START, *FEES])
        existing = self.probe(extensions={KEY: {"kept": True}})
        self.assertEqual(existing["body"]["extensions"][KEY], {"kept": True})
        self.assertNotIn(FINISH, existing["log"])
