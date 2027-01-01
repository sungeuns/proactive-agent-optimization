"""Keep the offline verification entry point runnable in the preview archive."""

import unittest

import verify

DISCOVERY = (*verify.PYTHON, "-m", "unittest", "discover", "-s", "tests")


class VerificationTests(unittest.TestCase):
    def test_full_checklist_can_be_loaded(self):
        checks = verify.CHECKS
        self.assertEqual(checks[0], DISCOVERY)
        self.assertEqual(len(checks), len(set(checks)))
        # Exercise both sides of the earlier truncation and each kind of
        # command in the affected block. Allow new commands and reordering.
        for name in (
            "catch_renew_lookup_kit",
            "catch_renew_quotepulse_fast",
            "catch_renew_cartbell_data",
            "patrol_store",
            "catch_renew_warmquote",
            "catch_renew_warmquote_demand",
            "catch_renew_warmquote_schedule",
            "catch_renew_warmquote_window",
            "catch_renew_warmquote_kit",
        ):
            self.assertIn((*verify.PYTHON, "-m", "optional." + name), checks)
        for command in (
            (*verify.PYTHON, "-m", "tools.offerwatch_profile"),
            ("node", "tests/offerwatch-packet.cjs"),
            ("node", "tests/renew-warmquote-browser.cjs", "--data-only"),
            ("node", "tests/renew-command-agent.cjs"),
            ("node", "tests/catch-sync.test.cjs"),
            (*verify.PYTHON, "-m", "tools.lantern_route_plugin", "--check"),
            (*verify.PYTHON, "examples/lantern/flare.py"),
            (*verify.PYTHON, "-I", "tools/lantern_catchup_local.py", "--help"),
            (*verify.PYTHON, "-m", "pao.conformance"),
        ):
            self.assertIn(command, checks)

    def test_entry_points_exist(self):
        for command in (*verify.CHECKS, *verify.GENERATORS):
            if command == DISCOVERY:
                continue
            with self.subTest(command=command):
                if command[:2] == verify.PYTHON and command[2] == "-m":
                    files = [command[3].replace(".", "/") + ".py"]
                else:
                    files = [
                        arg
                        for arg in command[1:]
                        if arg.endswith((".js", ".cjs", ".mjs", ".py"))
                    ]
                self.assertTrue(files)
                for name in files:
                    src = verify.ROOT / name
                    self.assertTrue(src.is_file(), name)
                    self.assertTrue(src.resolve().is_relative_to(verify.ROOT), name)
        for name in verify.BASELINES:
            self.assertTrue((verify.ROOT / name).is_file(), name)
