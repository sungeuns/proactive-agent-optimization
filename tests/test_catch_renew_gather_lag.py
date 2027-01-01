"""Physical response delays and source-backed screen evidence."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_gather_kit as kit
from optional import catch_renew_gather_lag as g


class Lag(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shop = g.load("first")
        cls.doc = g.compute()

    def test_controls(self):
        self.assertEqual(self.doc, json.loads(g.OUT.read_bytes()))
        self.assertEqual(
            [r["carts"]["cartCalls"] for r in self.doc["runs"]], [128, 128]
        )
        for m, expected in (
            ("early", (160, 16)),
            ("patch", (102, 9)),
            ("ahead", (248, 24)),
        ):
            n = self.doc["results"][m]
            self.assertEqual((n["second"], n["secondShown"]), expected)
            self.assertEqual((n["secondTargets"], n["secondFaces"]), (248, 24))
            self.assertEqual(n.get("falseDisplay", 0), 0)
        self.assertEqual(self.doc["results"]["patch"]["unknown"], 1)

    def test_filters(self):
        view = kit.measurements()
        for name, block in view.items():
            self.assertEqual(len(block["all"]), 3 if name == "lag" else 7)
            for key, vals in block["all"].items():
                self.assertEqual(
                    vals,
                    [
                        a + b
                        for a, b in zip(
                            block["html"][key], block["json"][key], strict=True
                        )
                    ],
                )
                self.assertEqual(vals[1::2], [248, 24])
        self.assertEqual(view["base"]["all"]["board"], [240, 248, 16, 24, 8])
        self.assertEqual(view["lag"]["all"]["ahead"], [248, 248, 24, 24, 0])

    def reject(self, change):
        s = deepcopy(self.shop)
        row = next(r for r in s["trials"] if r["method"] == "ahead")
        change(row)
        with self.assertRaises(ValueError):
            g.audit(s, False)

    def test_notice_lag(self):
        self.reject(lambda r: r["pauses"].update(changed=r["change"][1] - 399 * g.MS))

    def test_response_lag(self):
        self.reject(
            lambda r: r["pauses"].update(answered=r["calls"][1]["end"] - 49 * g.MS)
        )

    def test_wrong_stock(self):
        self.reject(lambda r: r["calls"][1]["result"]["rows"]["OW-C"].__setitem__(4, 0))

    def test_withdrawn(self):
        self.reject(lambda r: r["decisions"].update({"OW-G": [0, 0, True, 0]}))

    def test_pixel_break(self):
        def corrupt(r):
            frames = [group[0] for group in r["frames"] if group[0][1] == "OW-A"]
            frames[len(frames) // 2][1] = "unknown"

        self.reject(corrupt)
