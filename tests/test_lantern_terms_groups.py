"""Differential replay checks. Fixtures do not contribute to observations."""

import itertools
import json
import unittest
from collections import Counter

from optional import lantern_terms_groups as g


def rule(price="12.50", codes=("1", "2"), edited=None, **shared):
    rows = [
        {"itemcode": sku, "discountedprice": price, "minqty": "1", "discountrate": "12"}
        for sku in codes
    ]
    if edited:
        rows[0].update(edited)
    return g.expand({"promotionitems": json.dumps({"promotionitem": rows}), **shared})


def offer(**args):
    return {"7": rule(**args)}


class Groups(unittest.TestCase):
    def test_roundtrip(self):
        trials = [
            {},
            offer(),
            offer(codes=("1",)),
            offer(codes=("2", "3")),
            offer(clubid="1"),
            offer(edited={"minqty": "2"}),
            offer(price="10.50"),
            {"8": rule()},
        ]
        for first, end in itertools.product(trials, repeat=2):
            row = g.evaluate({1: first}, {1: end})
            g.check_pair(row)
            for grouped, blocks in [(False, False), (True, False), (True, True)]:
                wire = json.dumps(g.packet(first, end, grouped, blocks))
                self.assertEqual(
                    g.restore(first, json.loads(wire), grouped, blocks), end
                )

    def test_controlled_changes(self):
        init = offer()
        for changes, field in [
            ({"clubid": "1"}, "club"),
            ({"additionaliscoupon": "1"}, "coupon"),
            ({"minqty": "2"}, "quantity"),
            ({"promotionenddate": "2030-01-01"}, "deadline"),
            ({"remarks": "changed"}, "other"),
        ]:
            result = g.changes(init, offer(**changes))
            self.assertEqual((result["modified"], result[field]), (2, 2))
            self.assertEqual((result["common_checks"], result["item"]), (1, 0))
        self.assertEqual(g.changes(init, offer(price="12.5000"))["modified"], 0)
        self.assertEqual(g.changes(init, offer(price="13"))["different_amount"], 2)

    def test_member_exception_and_indirect(self):
        init = offer()
        end = offer(edited={"minqty": "3", "discountrate": "20"})
        c = g.changes(init, end)
        self.assertEqual(c["modified"], 1)
        self.assertEqual(c["adjacent_edit"], 1)
        self.assertEqual(c["common"], 0)
        self.assertEqual(c["miss_quantity"], 1)
        self.assertEqual(c["miss_rate"], 1)
        self.assertEqual(g.packet(init, end, True, True)[0][1], 0)
        st = g.changes(init, offer(edited={"minqty": "3"}, clubid="1"))
        self.assertEqual(
            (st["both"], st["common"], st["item"], st["modified"]), (1, 2, 1, 2)
        )

    def test_revision_partition(self):
        a, b = offer(), offer(clubid="2", promotionenddate="2027-01-01")
        row = g.packet(a, b, True, True)[0]
        self.assertEqual([v[0] for v in row[1]], [0, 2])
        self.assertEqual(row[2], [])
        for ix in (0, False, -1, 4):
            with self.assertRaises(ValueError):
                g.restore(a, [["7", [[0, []], [ix, []]], []]], True, True)

    def test_empty_repr(self):
        a, b = offer(), offer(discountrate="''")
        self.assertEqual(g.changes(a, b)["rate_format_only"], 2)
        self.assertEqual(g.normalize({0: a}), g.normalize({0: b}))
        self.assertNotEqual(
            g.normalize({0: a}), g.normalize({0: offer(discountrate="0")})
        )
        self.assertNotEqual(
            g.normalize({0: a}), g.normalize({0: offer(discountrate="NO_BODY")})
        )

    def test_ambiguous(self):
        self.assertEqual(rule(codes=("1", "1")), "duplicate_or_invalid")
        for price in ("0", "-1", "1e1", "NO_BODY", "1.00001", ""):
            self.assertEqual(rule(price=price), "price")
        for raw in ("bad", "{}", '{"group":[{},{}]}'):
            self.assertEqual(g.members(True, raw, ""), "structure")
        self.assertEqual(rule(edited={"unexpected": "2"}), "structure")

    def test_group_amount(self):
        raw = json.dumps(
            {
                "item": [
                    {"itemcode": "1", "isgiftitem": "0"},
                    {"itemcode": "2", "isgiftitem": "1"},
                ]
            }
        )
        header, values = g.expand(
            {"promotionitems": raw, "discountedprice": "9.90", "minqty": "2"}
        )
        self.assertEqual(header[1][0], "2")
        self.assertEqual(values["1"][0], 99000)
        self.assertNotEqual(values["1"], values["2"])

    def test_group_source(self):
        line = {"itemcode": "012", "discountedprice": "9.99", "minqty": "2"}
        group = {"groupid": "1", "promotionitems": {"promotionitem": line}}
        header, rows = g.expand({"groups": json.dumps({"group": group})})
        self.assertEqual(header[3][-2], "1")
        self.assertEqual(rows["012"][0:2], (99900, "2"))

    def test_counters(self):
        case = g.evaluate({1: offer()}, {1: offer(edited={"minqty": "2"})})
        g.check_pair(case)
        for field in ("same_amount", "modified", "item", "branches"):
            c = Counter(case["counts"])
            c[field] = -1
            with self.assertRaises(ValueError):
                g.check_pair({**case, "counts": c})
        case["wire"]["delta"][0] += 1
        with self.assertRaises(ValueError):
            g.check_pair(case)

    def test_panel(self):
        checked = g.verify()
        self.assertEqual(len(checked["series"]), 6)
        for span, part in checked["results"]["all"].items():
            c, wire = part["counts"], part["cost"]
            self.assertEqual(c["branches"] + c["absent"], 6 * c["pairs"])
            self.assertEqual(c["shared_reviews"], c["common_checks"] + c["item"])
            self.assertEqual(c["modified"] - c["common"], c["common_only_missed"])
            for tag in g.MODES:
                score = wire[tag]
                self.assertEqual(
                    score["origin_once"] * 1000, score["to_devices"]["1000"]
                )
            if span == "3":
                self.assertGreater(c["common_only_missed"], 0)
                self.assertLess(part["normalized"]["counts"]["modified"], c["modified"])
        checked["series"]["bareket"]["pairs"][0]["counts"]["modified"] += 1
        with self.assertRaises(ValueError):
            g.package(checked["series"])

    def test_scope_of_saving(self):
        raw = g.verify()["results"]["all"]["3"]
        c = raw["counts"]
        self.assertEqual((c["same_amount"], c["rate_format_only"]), (350846, 8176))
        normalized = raw["normalized"]["counts"]
        self.assertEqual(normalized["modified"], c["modified"] - 8176)
        self.assertEqual(
            (normalized["shared_reviews"], normalized["common_only_missed"]),
            (2568, 1414),
        )
        for data in (raw, raw["normalized"]):
            wire = data["cost"]
            self.assertGreater(
                wire["full"]["plain_bytes"], 10 * wire["blocks"]["plain_bytes"]
            )
            self.assertLess(
                wire["full"]["origin_once"], 10 * wire["blocks"]["origin_once"]
            )
            self.assertLess(
                wire["delta"]["origin_once"], 2 * wire["blocks"]["origin_once"]
            )


if __name__ == "__main__":
    unittest.main()
