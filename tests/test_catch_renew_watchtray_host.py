"""Check the offline adapter evidence without opening a network or invoking a reader."""

import unittest
from unittest.mock import patch

from optional import catch_renew_watchtray_host as host


class Host(unittest.TestCase):
    def test_offline(self):
        with (
            patch.object(host.subprocess, "run", side_effect=AssertionError),
            patch.object(host.shutil, "which", side_effect=AssertionError),
        ):
            self.assertEqual(
                host.compute(),
                {
                    "version": "2026.12.12",
                    "append_ids": 3,
                    "replace_ids": 1,
                    "mock_calls": 13,
                    "blocked_network_attempts": 0,
                    "missing_edit_rejected": True,
                    "denied_delete_ok": False,
                },
            )

    def test_arms_and_controls(self):
        def wrong_record(case):
            d = host.frozen()
            p = d["probe"]
            case(p)
            with self.assertRaises(ValueError):
                host.audit(d)

        wrong_record(lambda p: p.update(attempts=1))
        wrong_record(lambda p: p["calls"][0][3].pop("disable_notification"))
        wrong_record(lambda p: p["calls"][4].__setitem__(2, 105))
        wrong_record(
            lambda p: p["calls"][5][4]["reply_markup"]["inline_keyboard"][0].pop()
        )
        wrong_record(
            lambda p: p["calls"][6][3]["reply_markup"].update(inline_keyboard=None)
        )
        wrong_record(lambda p: p["decoded"].__setitem__(2, p["decoded"][0]))
        wrong_record(lambda p: p["calls"].append(p["calls"][0]))
        wrong_record(lambda p: p["fresh"].reverse())
        wrong_record(lambda p: p["audit"]["denied"].update(ok=True))
        wrong_record(lambda p: p["audit"]["missing"].update(rejected=1))
        wrong_record(lambda p: p["audit"]["absent"].update(ok=False))

    def test_hashes(self):
        with patch.object(host, "PIN", "0" * 64), self.assertRaises(ValueError):
            host.compute()
        for key in ("hashes", "script", "openclaw"):
            d = host.frozen()
            d[key] = None
            with self.assertRaises(ValueError):
                host.audit(d)
