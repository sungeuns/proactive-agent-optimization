import copy
import json
import unittest

from optional import catch_renew_extend as e


class Extend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(e.OUT.read_bytes())
        cls.cases = cls.record["main"]["cases"]
        cls.measured = e.verify()

    def test_coverage(self):
        self.assertEqual(
            self.measured["outcomes"],
            {"denied": 76, "ok": 52, "stale": 64, "stale_yes": 32, "stale_no": 32},
        )
        self.assertEqual(
            len({r[7] for c in self.cases for r in c["measure"]["base"]}), 1
        )
        self.assertEqual(
            [len({c["measure"][k][0][5] for c in self.cases}) for k in e.NAMES[:-1]],
            [1, 7, 1, 7, 7],
        )
        self.assertEqual(
            sum(v["requests"] for v in self.measured["metrics"].values()), 168
        )

    def test_meter(self):
        m = self.measured["metrics"]
        self.assertEqual(
            [m[k]["wire"] for k in e.NAMES], [23664, 23872, 15096, 15607, 9849, 194029]
        )
        self.assertEqual(
            [m[k]["sql"] for k in e.NAMES], [600, 728, 600, 728, 728, 7424]
        )
        self.assertEqual(
            m["extra_brief"]["dispatch_sql"] - m["brief"]["dispatch_sql"], 128
        )
        self.assertEqual(m["extra_brief"]["requests"], 8)
        self.assertEqual(m["separate"]["requests"], 128)

    def test_extension_projection(self):
        for c in self.cases:
            r = c["measure"]["extra_brief"][0]
            _, v, _ = e.unpack(r, "extra_brief", None, 0, r[7])
            self.assertEqual({row["sku"] for row in v}, set(e.KEYS))
            for item in v:
                self.assertIn("regular_price", item["prices"])
                self.assertIn("text", item["add_to_cart"])
                self.assertNotIn("_links", item)
                self.assertEqual(item["extensions"]["ow_lab"].keys(), {"can_add_one"})
                self.assertIs(type(item["extensions"]["ow_lab"]["can_add_one"]), bool)

    def test_guest(self):
        for c in self.cases:
            for i, row in enumerate(c["guest"]):
                self.assertEqual(row[0], e.KEYS[i])
                self.assertEqual(row[5][-1], 201 if c["free"] & (1 << i) else 400)
            self.assertEqual(c["reset"][2], [0, 0, 0])

    def test_wrong_round(self):
        d = copy.deepcopy(self.record)
        c = d["main"]["cases"]
        c[1]["measure"]["one"][0][5] = c[0]["measure"]["one"][0][5]
        with self.assertRaises(ValueError):
            e.audit(d)

    def test_tamper(self):
        for name, index, value in (
            ("base", 0, "bad"),
            ("extra", 1, 0),
            ("one", 7, None),
            ("separate", 8, "public"),
            ("extra_brief", 3, 0),
        ):
            d = copy.deepcopy(self.record)
            d["main"]["cases"][0]["measure"][name][0][index] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                e.audit(d)
