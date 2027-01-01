"""Verify actual host evidence and reject inconsistent clocks and local results."""

import json
import unittest

from optional import dispatch_host as host


class DispatchHostTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(host.REPORT.read_bytes())
        self.logs = self.data["logs"]
        self.disk = self.logs["trials"][4]["logs"]

    def test_reproduce_all_private_paths_and_pinned_sources(self):
        self.assertEqual(host.report(self.logs), self.data)
        summary = self.data["summary"]
        for name, count in (
            ("ram-A", 0),
            ("disk-A", 40),
            ("immediate-A", 39),
            ("immediate-B", 48),
            ("ram-B", 48),
            ("disk-B", 48),
        ):
            self.assertEqual(summary[name]["received"], count)
            self.assertEqual(summary[name]["carts"], 80)
            self.assertEqual(summary[name]["reads"], 4)
        for key in host.CONTROLS:
            self.assertEqual(summary[key], {"received": 0, "dropped": 48})

    def test_guard_retained_rows_on_revoked_approvals(self):
        sale, resume = self.logs["trials"][2]["logs"][1:3]
        self.assertEqual(len(sale["inbox"]), 47)
        self.assertEqual(sale["inbox"], resume["inbox"])
        self.assertEqual(len(resume["visible"]), 39)
        resume["visible"].append(7)
        with self.assertRaises(ValueError):
            host.report(self.logs)

    def test_guard_late_or_superseded_candidates(self):
        for control in self.logs["controls"]:
            control["inbox"].append(self.disk[2]["inbox"][0])
            with self.assertRaises(ValueError):
                host.report(self.logs)
            control["inbox"].clear()
        self.logs["controls"][0]["body"] = self.disk[1]["body"]
        with self.assertRaises(ValueError):
            host.report(self.logs)

    def test_guard_extra_reads_and_changed_clocks(self):
        self.disk[0]["reads"] += 1
        with self.assertRaises(ValueError):
            host.report(self.logs)
        self.disk[0]["reads"] -= 1
        self.disk[2]["end"] = self.logs["trials"][4]["sale"] + host.AGE
        with self.assertRaises(ValueError):
            host.report(self.logs)

    def test_reject_tampered_cart_and_cross_registration_price(self):
        cart = self.disk[1]["carts"][0]
        cart[3] += 1
        with self.assertRaises(ValueError):
            host.report(self.logs)
        cart[3] -= 1
        self.disk[2]["inbox"][0][2] = self.disk[2]["inbox"][1][2]
        with self.assertRaises(ValueError):
            host.report(self.logs)

    def test_reject_duplicate_check_and_resume_after_revocation(self):
        self.disk[2]["carts"].append(self.disk[2]["carts"][0])
        with self.assertRaises(ValueError):
            host.report(self.logs)
        self.disk[2]["carts"].pop()
        self.disk[2]["inbox"][0][0] = 7
        with self.assertRaises(ValueError):
            host.report(self.logs)


if __name__ == "__main__":
    unittest.main()
