"""Tamper and attribution checks for the limited-request store trial."""

import unittest

from optional import catch_renew_flash as m


class Flash(unittest.TestCase):
    def test_recompute(self):
        d = m.check()
        self.assertEqual([v["trials"] for v in d["pooled"].values()], [12] * 4)
        self.assertEqual([v["gets"] for v in d["pooled"].values()], [36] * 4)
        self.assertEqual(sum(x["shown"] for x in d["controls"].values()), 0)
        self.assertEqual([d["filtered"][k]["shown"] for k in m.LANES[2:]], [2, 2])

    def test_exact_screen(self):
        row = m.raw("offers")["rows"][0]
        self.assertTrue(m.audit(row)["lanes"]["wake_json"]["shown"])
        for frame in row["frames"]:
            frame[-1] = "blank"
        self.assertFalse(m.audit(row)["lanes"]["wake_json"]["shown"])

    def test_wrong_price(self):
        row = m.raw("offers")["rows"][0]
        row["frames"][0][-1] = "wrong"
        with self.assertRaises(ValueError):
            m.audit(row)

    def test_additional_get(self):
        row = m.raw("offers")["rows"][0]
        gets = row["requests"]["wake_html"]["gets"]
        gets.append(gets[-1])
        with self.assertRaises(ValueError):
            m.audit(row)

    def test_no_signal_leakage(self):
        row = m.raw("offers")["rows"][0]
        row["requests"]["wake_json"]["gets"][1][0] += "?product=10"
        with self.assertRaises(ValueError):
            m.audit(row)

    def test_cancel_terms(self):
        row = m.raw("edges")["rows"][1]
        row["changes"][-1][-1]["cancel"] = False
        with self.assertRaises(ValueError):
            m.audit(row)

    def test_filter_records_cost(self):
        row = m.raw("filter")["rows"][0]
        del row["cost"][0]
        with self.assertRaises(ValueError):
            m.audit(row)

    def test_seller_did_not_see_credentials(self):
        data = m.raw("offers")
        data["audit"][0][-1].append("cookie")
        with self.assertRaises(ValueError):
            m.group("offers", data)

    def test_no_early_wake(self):
        row = m.raw("edges")["rows"][0]
        row["requests"]["wake_html"]["gets"][1][2] = row["changes"][0][0] - 1
        with self.assertRaises(ValueError):
            m.audit(row)
