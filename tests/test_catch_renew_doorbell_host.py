"""Inspect the generated offer table, read trace, spending and actual wake counts."""

import unittest

from optional import catch_renew_doorbell_host as lab


class DoorbellHost(unittest.TestCase):
    def setUp(self):
        self.data = lab.read()
        self.case = self.data[0]

    def test_native(self):
        self.assertEqual(
            lab.audit(self.data), {"received": 48, "min_ms": 2, "max_ms": 17}
        )

    def reject(self):
        with self.assertRaises(ValueError):
            lab.audit(self.data)

    def test_lost_notice(self):
        self.case["live"]["notices"].pop()
        self.reject()

    def test_quote_mismatch(self):
        self.case["snaps"][2]["quote"]["prices"]["shift"] -= 1
        self.reject()

    def test_public_html(self):
        row = self.case["snaps"][3]
        row["html"] = row["html"].replace("102000", "100000")
        self.reject()

    def test_idle_does_not_poll(self):
        log = self.case["live"]["logs"]["idle"]
        log.append([log[-1][0], "resources/read", 7, "offerwatch://lab/latest"])
        self.reject()

    def test_stale_signal(self):
        x = next(x for x in self.case["live"]["reads"] if x.get("reject") == "rewind")
        del x["reject"]
        self.reject()

    def test_spent_after_restart(self):
        self.case["cold"]["reads"][0]["actions"][0]["ids"].append("later")
        self.reject()

    def test_separate_processes(self):
        self.case["cold"]["pid"] = self.case["live"]["pid"]
        self.reject()
