"""Keep scheduled work, a direct launch and actual visible pixels separate."""

import json
import re
import unittest

from optional import catch_renew_command as lab


class Scheduled(unittest.TestCase):
    def setUp(self):
        self.data = lab.read()
        self.short = self.data["runs"][1]

    def invalid(self):
        with self.assertRaises(ValueError):
            lab.audit(self.data)

    def test_screen(self):
        text = (lab.ROOT / "docs/renew-command.ko.html").read_text()
        ui = json.loads(re.search(r'id="records">([^<]*)</script>', text)[1])
        self.assertEqual(ui["runs"], lab.audit(self.data))
        for n, row in enumerate(ui["runs"]):
            s = row["scores"][1]
            self.assertEqual(self.data["frames"][s["frame"]], ui["frame"])
            self.assertEqual(s["shadow"], [[2, 3], [2, 3], [2, 0], [5, 0]])
            if n:
                self.assertLess(row["panel"], s["ttl"] - row["offline"])
                self.assertGreaterEqual(row["scheduled"] + row["offline"], s["ttl"])
                self.assertLessEqual(row["pick"], row["result"])
                self.assertLess(row["result"], row["panel"])

    def test_missing_scheduled_history(self):
        self.short["history"].pop()
        self.invalid()

    def test_unverified_notification(self):
        self.short["events"][2]["panel"][2] = "0" * 64
        self.invalid()

    def test_just_expired(self):
        e = self.short["events"][2]
        e["panel"][0] = e["view"]["until"]
        self.invalid()

    def test_changed_total(self):
        self.short["events"][2]["quotes"][0][-1] += 1
        self.invalid()

    def test_cancellation(self):
        self.short["events"][5]["quotes"] *= 2
        self.invalid()

    def test_delivery(self):
        self.short["history"][0][3] = True
        self.invalid()

    def test_refreshed_price(self):
        self.short["issues"][1][4][0][1] += 1
        self.invalid()

    def test_wrong_owner(self):
        self.short["sameJob"] = False
        self.invalid()

    def test_missing_stop(self):
        self.short["stopped"] = self.short["restart"]
        self.invalid()
