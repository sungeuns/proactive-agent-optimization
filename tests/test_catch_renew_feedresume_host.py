"""Exercise the normalized handoff evidence without installing readers or using a socket."""

import unittest
from unittest.mock import patch

from optional import catch_renew_feedresume_host as host


class FeedResume(unittest.TestCase):
    def test_offline(self):
        with (
            patch.object(host.m.rss, "local", side_effect=AssertionError),
            patch.object(host.m, "init", side_effect=AssertionError),
        ):
            self.assertEqual(
                host.compute(),
                {
                    "cases": 4,
                    "unread_2": 4,
                    "early_read_2": 0,
                    "watch_2": 0,
                    "recent_2": 2,
                    "still_current_2": 1,
                },
            )

    def test_each_field_bound(self):
        for name, c in host.frozen()["cases"].items():
            for section, row in c.items():
                for key in row:
                    data = host.frozen()
                    del data["cases"][name][section][key]
                    with self.assertRaises(ValueError):
                        host.audit(data)

    def test_reader_semantics(self):
        for path, fake in [
            (("same", "blog", "scan"), [True, False]),
            (("same", "blog", "after_completion"), [[2, 2, "new"]]),
            (("closed", "blog", "before"), []),
            (("closed", "blog", "after_read_2"), []),
            (("retained", "blog", "missed_inbox"), [[2, 2, "new"], [3, 3, "new"]]),
            (("retained", "hermes", "recent"), [3]),
            (("retained", "hermes", "restart"), {"output": [2, 3], "seen": [1, 2, 3]}),
            (("closed", "basket", "old_check"), "drop"),
            (("cheaper", "basket", "head_check"), "repeat"),
        ]:
            name, group, key = path
            data = host.frozen()
            data["cases"][name][group][key] = fake
            with self.assertRaises(ValueError):
                host.audit(data)

    def test_pin_and_tool(self):
        with patch.object(host, "PIN", "0" * 64), self.assertRaises(ValueError):
            host.compute()
        data = host.frozen()
        data["tools"]["feed.py"] = "0" * 64
        with self.assertRaises(ValueError):
            host.audit(data)
