"""Replay public Woo product and theme observations without a store or network."""

import json
import unittest
from copy import deepcopy

from optional import evening_woo_public as addon
from tools.sale_times import Invalid, unique


class PublicRead(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(addon.REPORT.read_bytes(), object_pairs_hook=unique)
        self.rows = self.data["records"]

    def test_surface_concordance(self):
        self.assertEqual(
            addon.grade(self.data), {"visible": 3, "silent": 22, "matched_cart": 1}
        )
        for key in ("both", "extended", "active"):
            row = self.rows[key]["result"]
            self.assertNotEqual(row["theme"], row["product"]["price_marker"])
            self.assertEqual(row["theme"], row["direct"])
        info = self.rows["extended"]["result"]["product"]["extension"]
        w = self.rows["cart"]["result"]["window"]
        self.assertEqual(
            (info["instance"], info["start"], info["end"]),
            (w["instance"], w["from"], w["until"]),
        )

    def test_no_scheduled_or_private_copy(self):
        for key in (
            "off",
            "admin",
            "manager",
            "admin_page",
            "password",
            "production",
            "no_evening",
            "absent",
            "stock_status_view",
            "catalog_visibility_view",
            "status_view",
            "planned",
            "lag",
            "expired",
            "cancel",
        ):
            self.assertEqual(self.rows[key]["result"]["theme"], [])
            self.assertFalse(self.rows[key]["result"]["product"].get("extension"))

    def test_catches_malformed_or_leaked_evidence(self):
        for case in (
            "visible_time",
            "end",
            "field",
            "duplicate",
            "manager",
            "token",
            "cross",
        ):
            bad = deepcopy(self.data)
            rows = bad["records"]
            marker = rows["both"]["result"]["theme"]
            data = rows["both"]["result"]["list"]["extension"]
            if case == "visible_time":
                marker[0] = marker[0].replace(" UTC", " KST")
            elif case == "end":
                data["end"] += 1
            elif case == "field":
                data["price"] = 97500
            elif case == "duplicate":
                marker.append(marker[0])
            elif case == "manager":
                rows["manager"]["result"]["theme"] = marker
            elif case == "token":
                rows["cart"]["result"]["window"]["check"] = "unexpected"
            elif case == "cross":
                data["read"] = data["end"]
            with self.subTest(case=case), self.assertRaises(Invalid):
                addon.grade(bad)


if __name__ == "__main__":
    unittest.main()
