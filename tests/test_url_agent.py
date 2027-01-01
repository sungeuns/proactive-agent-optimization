"""Regression tests without a running WooCommerce instance or agent."""

import json
import unittest
from copy import deepcopy
from urllib.parse import parse_qs, unquote, urlsplit

from optional import url_agent as a


class UrlAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = json.loads(a.STORE.read_bytes())
        cls.result = json.loads(a.REPORT.read_bytes())
        cls.inputs = a.fixture(cls.store)
        cls.rows = cls.inputs["pages"]
        cls.observations = dict(
            zip(cls.inputs["calls"], cls.result["capture"]["out"], strict=True)
        )

    def test_replay(self):
        a.verify(self.store, self.result)
        self.assertEqual(len(self.observations), 7608)
        self.assertEqual(sum(row[2] for row in self.observations.values()), 1452)
        self.assertEqual(sum(len(row) - 3 for row in self.observations.values()), 65)
        self.assertEqual(
            sum(
                len(x)
                for key in ("full", "enroll")
                for x in self.store["pages"][key]["checks"].values()
            ),
            244,
        )

    def test_addresses(self):
        for n in a.SIZES:
            key = f"wp{n}"
            params = parse_qs(urlsplit(self.inputs["routes"][key]).query)
            self.assertEqual(
                params["slug"][0].split(","),
                [url.split("/")[-2] for url in a.urls()[-n:]],
            )
            self.assertEqual([r["link"] for r in self.rows[key]], a.urls()[-n:])
        self.assertIn("독서등", unquote(a.urls()[-1]))
        self.assertEqual(len(self.inputs["routes"]["wp100"]), 7527)
        self.assertFalse(self.observations["wp20", 0, 20, 4096, "text"][2])
        self.assertTrue(self.observations["wp25", 0, 25, 4096, "text"][2])
        self.assertEqual(self.observations["wp25", 0, 25, 20000, "text"][1], 4100)
        self.assertFalse(self.observations["wp25", 0, 25, 4096, "plain"][2])

    def test_limits(self):
        for cap, n in [(4096, 5), (20000, 29)]:
            for k in ("full", "dense"):
                for j in range(0, 100, n):
                    self.assertFalse(
                        self.observations[k, j, min(100 - j, n), cap, "text"][2]
                    )
                self.assertTrue(self.observations[k, 50, n + 1, cap, "text"][2])
                self.assertEqual(
                    self.result["sweeps"][k][str(cap)]["largest_tested_all"], n
                )
        self.assertEqual(
            self.result["sweeps"]["full"]["4096"]["groups"]["6"], [17, 52, True]
        )
        self.assertEqual(
            self.result["sweeps"]["full"]["4096"]["groups"]["7"], [15, 2, True]
        )
        self.assertEqual(
            self.result["sweeps"]["enroll"]["4096"]["groups"]["20"], [5, 40, False]
        )

    def test_registration_and_identity(self):
        requested = a.urls()[::-1]
        enrolled = self.rows["enroll"]
        registered = a.register(requested, enrolled)
        self.assertEqual(registered[0]["id"], 109)
        for bad in [
            enrolled[1:],
            enrolled[:-1] + enrolled[:1],
            self.rows["thin"],
            enrolled[:-1] + [dict(enrolled[-1], sku="")],
        ]:
            self.assertIsNone(a.register(requested, bad))
        for name in ("collision", "early", "repeat", "replacement"):
            self.assertIsNone(
                a.candidates(
                    registered, self.rows[name], complete=name in ("collision", "early")
                )
            )
        self.assertEqual(a.candidates(registered, self.rows["missing_first"]), [109])
        self.assertIsNone(
            a.candidates(registered, self.rows["missing_first"], complete=True)
        )
        self.assertEqual(a.candidates(registered, self.rows["sales"][::-1]), [109])
        for bad in [
            dict(self.rows["budget"][0], is_on_backorder=True),
            dict(self.rows["budget"][0], on_sale=False),
        ]:
            self.assertEqual(a.candidates(registered, [bad]), [])
        self.assertEqual(self.result["shortlists"]["dense"], [109])

    def test_prefix_and_spill(self):
        for cap, count in ((4096, 5), (20000, 31)):
            row = self.observations["full", 0, 100, cap, "text"]
            self.assertEqual(row, self.observations["full", 0, 100, cap, "markdown"])
            self.assertEqual(len(row), 5)
            clipped = json.dumps(self.rows["full"], indent=2, ensure_ascii=False)[
                : row[0]
            ]
            with self.assertRaises(json.JSONDecodeError):
                json.loads(clipped)
            prefix = a.loose(clipped)
            self.assertEqual(prefix, self.rows["full"][:count])
            self.assertEqual(a.candidates(self.rows["enroll"], prefix), [])
            self.assertEqual(self.result["paths"][f"{cap}/full/inline"][-1], None)
            self.assertEqual(self.result["paths"][f"{cap}/full/spill"][-1], [109])
        self.assertEqual(self.result["paths"]["4096/full/split"], [27, 0, 92419, [109]])
        self.assertEqual(
            self.result["paths"]["20000/sales/inline"], [2, 0, 21794, [109]]
        )
        self.assertIsNone(self.result["paths"]["20000/dense/inline"][-1])

    def test_evidence_mutation(self):
        for i in (0, 1, 2, 3):
            tampered = deepcopy(self.result)
            tampered["capture"]["out"][0][i] = 0
            with self.assertRaises(ValueError):
                a.verify(self.store, tampered)
        bad = deepcopy(self.store)
        bad["pages"]["enroll"]["checks"]["n1"].pop()
        with self.assertRaises(ValueError):
            a.verify(bad, self.result)
