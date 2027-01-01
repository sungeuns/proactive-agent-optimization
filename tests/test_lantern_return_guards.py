"""Exercise the actual local PHP renderer on deterministic in-memory WordPress doubles."""

import shutil
import subprocess
import unittest
from pathlib import Path

from tools import lantern_board_digest as digest

PROBE = Path(__file__).with_name("lantern_return_guards.php").resolve()
LOCAL = PROBE.parents[1] / "artifacts/woo/runtime/usr"


class ReturnGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for php, env in (
            (
                LOCAL / "bin/php8.5",
                {"LD_LIBRARY_PATH": str(LOCAL / "lib/x86_64-linux-gnu")},
            ),
            (shutil.which("php"), {}),
        ):
            if not php or not Path(php).is_file():
                continue
            cli = [str(php), "-n"]
            probe = subprocess.run(
                cli
                + [
                    "-r",
                    "exit(PHP_VERSION_ID >= 80200 && PHP_INT_SIZE === 8 ? 0 : 1);",
                ],
                capture_output=True,
                check=False,
                env=env,
                timeout=5,
            )
            if probe.returncode == 0:
                cls.cli = cli
                cls.env = env
                return
        raise unittest.SkipTest(
            "No 64-bit PHP 8.2+ CLI for isolated Return renderer tests"
        )

    def run_php(self, mode):
        result = subprocess.run(
            [*self.cli, str(PROBE), mode],
            capture_output=True,
            check=False,
            encoding="utf-8",
            env=self.env,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout[:1000])
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_anonymous_single_page_only(self):
        self.assertEqual(self.run_php("guest"), "")

    def test_enrollment_policy_and_time_of_return(self):
        self.assertEqual(self.run_php("policy"), "")

    def test_raw_members_and_identity(self):
        self.assertEqual(self.run_php("members"), "")

    def test_coupon_restrictions(self):
        self.assertEqual(self.run_php("rules"), "")

    def test_full_list_limits_and_overflow(self):
        html = self.run_php("limits")
        self.assertEqual(len(html), 32768)
        parsed = digest.parse(html)
        self.assertEqual(len(parsed.offers), 151)
        self.assertEqual(parsed.validate(), 450)

    def test_complete_response_or_no_list(self):
        expected = digest.Digest(
            (
                digest.b.Board(
                    "SALE0001", 1800003600, ((1, "TEA-1"), (2, "TEA-2")), True
                ),
                digest.b.Board("SALE0002", 1800003600, ((1, "TEA-1"),), True),
            )
        )
        self.assertEqual(self.run_php("response"), expected.render(public=True))
