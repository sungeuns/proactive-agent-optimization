"""Run the packaged Woo callback locally, with no live WordPress or HTTP service."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "artifacts/woo/runtime/usr"


class PublicRenewal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        local = LOCAL / "bin/php8.5"
        cls.env = {"LANG": "C", "TZ": "UTC"}
        if local.is_file():
            cls.php = str(local)
            cls.env["LD_LIBRARY_PATH"] = str(LOCAL / "lib/x86_64-linux-gnu")
        else:
            cls.php = shutil.which("php")
        if not cls.php:
            raise unittest.SkipTest("Optional PHP CLI not installed")

    def run_case(self, name):
        result = subprocess.run(
            [
                self.php,
                "-n",
                "-d",
                "display_errors=stderr",
                "tests/catch-renew-helper.php",
                name,
            ],
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(result.stderr, b"")
        report = json.loads(result.stdout)
        self.assertEqual(report["case"], name)
        self.assertGreater(report["checks"], 0)

    def test_missing_or_refused_registration(self):
        for case in ("no-api", "no-schema", "api-failed"):
            with self.subTest(case=case):
                self.run_case(case)

    def test_approved_identity_amounts_and_observation_intervals(self):
        self.run_case("validate")

    def test_request_scope_and_cleanup(self):
        self.run_case("requests")

    def test_public_token_is_not_authentication(self):
        self.run_case("public")

    def test_product_visibility_currency_stock_and_identity(self):
        self.run_case("products")
