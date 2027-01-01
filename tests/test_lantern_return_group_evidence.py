"""Replay measured group requests and challenge the scope of the comparison."""

import unittest
from copy import deepcopy

from examples.lantern.returning import exercise
from optional import lantern_return_group as m


class GroupMeasurement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = m.load()

    def test_example(self):
        example = exercise()
        self.assertEqual(
            (
                example["watches"],
                example["returnReads"],
                example["guestCarts"],
                example["repeat"],
                example["externalDeliveries"],
            ),
            (20, 1, 1, "spent", 0),
        )
        self.assertEqual([c["krw"] for c in example["candidates"]], [94200])

    def test_actual_costs(self):
        cases = m.check(self.doc)
        self.assertEqual((self.doc["requests"], self.doc["orders"]), (81, 0))
        self.assertEqual(
            [(r["each"]["requests"], r["group"]["requests"]) for r in cases],
            [(3, 3), (12, 3), (22, 3), (22, 3)],
        )
        for k, a, b in (
            ("elapsed", 27769, 1853),
            ("wire", 218956, 20100),
            ("public_wire", 209320, 10466),
        ):
            self.assertEqual(
                [sum(row[t][k] for row in cases[2:]) for t in ("each", "group")], [a, b]
            )

    def test_group_provenance(self):
        row = self.doc["rows"][2]
        page = m.d.b.Page(**self.doc["install"]["pages"][0])
        subs = m.exp.watches(self.doc["setup"]["ids"], row["item"], 20)
        offer = self.doc["background"]["rows"][0]
        expected = m.exp.r.content(row["arms"]["each"]["reads"][0])
        last = row["arms"]["each"]["closed"]
        for keys, value in [
            (("repeat", 0, 0), "ready"),
            (("outcomes", 19, 1, "sku"), "TEA-1"),
            (("carts", 0, "total"), 104200),
            (("carts", 0, "wire"), 0),
            (("reads", 0, "cache"), None),
            (("reads", 0, "data", "content", "rendered"), ""),
            (("reads", 0, "n"), 2),
            (("reads", 0, "cpu"), True),
            (("finish",), last - 1),
            (("outcomes", 0, 0), "ready"),
            (("reads",), []),
        ]:
            with self.subTest(keys=keys):
                arm = deepcopy(row["arms"]["group"])
                target = arm
                for k in keys[:-1]:
                    target = target[k]
                target[keys[-1]] = value
                with self.assertRaises(RuntimeError):
                    m.check_arm(arm, page, subs, offer, expected, True, last)


if __name__ == "__main__":
    unittest.main()
