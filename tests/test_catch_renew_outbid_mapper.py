"""Separately check the projected KRW units, delivery scope and trial boundaries."""

import unittest
from copy import deepcopy

from optional import catch_renew_outbid_mapper as mapper


class MerchantShipping(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = mapper.read()
        cls.country = cls.data["shops"]["national"]["rows"]
        cls.zones = cls.data["shops"]["postcodes"]["rows"]

    def test_amounts(self):
        self.assertEqual(
            [int(x["flatRateMicros"]) for x in self.country],
            [0, 999_000_000, 1_000_000, 1_000_000, 4_000_000, 4_000_000, 13_000_000],
        )
        self.assertEqual(
            [x["carts"][0]["total"] for x in self.country],
            [96000, 96999, 97000, 97200, 100000, 100001, 109000],
        )

    def test_region(self):
        self.assertEqual(
            [int(x["flatRateMicros"]) // 1_000_000 for x in self.zones],
            [700, 50, 4, 4, 13, 4],
        )
        for row in self.zones:
            self.assertEqual(len(row["shippingDetails"]), 2)
            self.assertNotEqual(*row["configured"])
            self.assertEqual(row["location"], "KR")

    def test_discrepancy(self):
        hits = [
            sum(
                row["flatRateMicros"] == str(cart["shipping"] * 1000000)
                for row in rows
                for cart in row["carts"]
            )
            for rows in (self.country, self.zones)
        ]
        self.assertEqual(hits, [4, 2])
        self.assertEqual(mapper.validate(self.data), sum(hits))

    def test_extracted_fields(self):
        for group in (self.country, self.zones):
            self.assertEqual(len({row["html"] for row in group}), 1)
            for row in group:
                for detail in row["shippingDetails"]:
                    self.assertNotIn("shippingRate", detail)
                    self.assertEqual(
                        detail["shippingDestination"][0]["addressCountry"], "KR"
                    )

    def test_tamper(self):
        for path, x in [
            (("national", "rows", 0, "carts", 0, "unit"), 95999),
            (("national", "rows", 2, "flatRateMicros"), "1000000000"),
            (
                (
                    "postcodes",
                    "rows",
                    0,
                    "shippingDetails",
                    0,
                    "shippingDestination",
                    0,
                    "postalCode",
                ),
                ["63122"],
            ),
            (("postcodes", "rows", 5, "location"), "US"),
            (("national", "end", 1), 1),
        ]:
            with self.subTest(path=path):
                d = deepcopy(self.data)
                node = d["shops"]
                for k in path[:-1]:
                    node = node[k]
                node[path[-1]] = x
                with self.assertRaises(ValueError):
                    mapper.validate(d)

    def test_missing(self):
        altered = deepcopy(self.data)
        altered["shops"]["postcodes"]["rows"].pop()
        with self.assertRaises(ValueError):
            mapper.validate(altered)

    def test_no_ambiguous_patch(self):
        for s in ("", "test test"):
            with self.assertRaises(ValueError):
                mapper.replace(s, "test", "other")
