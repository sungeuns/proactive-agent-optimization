import json
import unittest
from copy import deepcopy

from optional.woo.floor_seller import RESULT, minimum, public
from optional.woo.floor_seller_audit import audit


class SellerFloorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(RESULT.read_bytes())
        cls.cases = {
            c["name"]: {z["country"]: z for z in c["zones"]} for c in cls.data["cases"]
        }

    def test_cart_reconstruction(self):
        report = audit(self.data)
        self.assertEqual(
            [report[k] for k in ("carts", "selections", "zones", "reported")],
            [96, 182, 22, 13],
        )
        for limit in report["thresholds"].values():
            self.assertEqual(limit["guard"]["missed"], 0)
        self.assertEqual(report["thresholds"]["100000"]["guest"]["missed"], 15)
        self.assertEqual(report["thresholds"]["97000"]["all_guest"]["missed"], 7)
        self.assertEqual(report["thresholds"]["97000"]["guard"]["skipped"], 10)

    def test_choice_and_charging(self):
        self.assertEqual(
            self.cases["threshold"]["KR"]["carts"][1]["auto"], [25000, 120000]
        )
        self.assertEqual(self.cases["threshold"]["KR"]["floor"], 110000)
        self.assertEqual(
            self.cases["multiple"]["KR"]["carts"][1]["selected"],
            [[3000, 98000], [15000, 110000]],
        )
        for country, n in (("KR", 98000), ("JP", 100000)):
            self.assertEqual(self.cases["both"][country]["floor"], n)
            self.assertEqual(self.cases["either"][country]["floor"], 95000)

    def test_no_buyer_or_internal_fields(self):
        for case in self.cases.values():
            for country, z in case.items():
                expected = {
                    "country": country,
                    "sku": "LAMP",
                    "complete": z["floor"] is not None,
                }
                if z["floor"] is not None:
                    expected["minimum_krw"] = z["floor"]
                    self.assertTrue(
                        all(
                            z["floor"] <= v
                            for row in z["carts"]
                            for _, v in row["selected"]
                        )
                    )
                self.assertEqual(public(country, z["policy"]), expected)
        self.assertIsNone(self.cases["local"]["KR"]["floor"])
        self.assertEqual(self.cases["local"]["JP"]["floor"], 100000)

    def test_unrecognized_scope(self):
        facts = self.cases["single"]["KR"]["policy"]
        for change in (
            {"mode": "other"},
            {"flat": []},
            {"flat": [False]},
            {"discount": 0},
            {"price": False},
            {"minimum": -1},
            {"grants": 1},
            {"unseen": True},
            {"incomplete": "late"},
        ):
            result = public("KR", facts | change)
            self.assertFalse(result["complete"])
            self.assertNotIn("minimum_krw", result)
        with self.assertRaises(ValueError):
            public("XX", facts)
        self.assertIsNone(minimum({}))

    def test_evidence_changes(self):
        for field, value in (
            ("floor", 120000),
            ("country", "XX"),
            ("policy", {}),
            ("carts", []),
        ):
            data = deepcopy(self.data)
            data["cases"][0]["zones"][0][field] = value
            with self.assertRaises(ValueError):
                audit(data)
