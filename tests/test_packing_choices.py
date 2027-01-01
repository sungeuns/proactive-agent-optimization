"""Public price, one empty cart and a last independent quote under changing fees."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import test_bouquet_cart as guest
from tests import test_bouquet_parse as public
from tools import packing as p
from tools.packing_demo import demo

WATCH = [[i, "LEAD-" + chr(i + 55), 100000] for i in (10, 11, 12)]
FLAGS = public.POLICY | {
    "watch": WATCH,
    "origin": "https://shop.example",
    "until": public.BASE + 60,
}
CLEAR = (0, 0, 0)
B = (2200, 0, 0)
C = (2200, 1, 0)
NONE = (1, 1, 1)


def records(fees):
    return [
        public.evidence(item, instance=public.INSTANCE[:-2] + str(item[0]))
        | {"packing": fee}
        for item, fee in zip(WATCH, fees, strict=True)
    ]


class Shop:
    def __init__(self, sequence):
        self.steps = iter(sequence)
        self.traffic = []
        self.picks = []
        self.paths = []
        self.charges = {}
        self.public = None
        self.added = None
        self.before = None
        self.final = None

    def __call__(self, path, token=None, payload=None):
        self.paths.append(path)
        if path.startswith(p.c.API + "products"):
            assert token is None and payload is None
            assert "include=10,11,12&" in path and "price_html" not in path
            data = []
            for item in reversed(WATCH):
                rec = public.entry(item, instance=public.INSTANCE[:-2] + str(item[0]))
                rec.pop("price_html")
                rec["extensions"][p.FIELD] = {"packing": 0}
                data.append(rec)
            if self.public:
                self.public(data)
        elif path == guest.CART:
            assert token is None and payload is None
            data = guest.empty({"country": "KR", "postcode": ""})
        elif path.endswith("update-customer"):
            assert token == "guest"
            assert payload["shipping_address"]["postcode"] == "04524"
            data = guest.empty(guest.ADDRESS)
            self.start, self.last = next(self.steps)
            data["extensions"] = {p.FIELD: {"offers": records(self.start)}}
            if self.before:
                self.before(data)
        elif path.endswith("add-item"):
            assert token == "guest" and payload["quantity"] == 1
            self.picks.append(payload["id"])
            data = self.quote(self.start)
            if self.added:
                self.added(data)
        else:
            assert path == "challenge" and token == "guest"
            data = self.quote(self.last)
            if self.final:
                self.final(data)
        raw = p.c.compact(data)
        self.traffic.append(
            [
                public.BEGAN,
                public.BEGAN,
                201 if path.endswith("add-item") else 200,
                len(raw),
            ]
        )
        return raw, "guest"

    def quote(self, fees):
        key = self.picks[-1]
        index = key - 10
        data = guest.quote(
            fee=self.charges.get(key, fees[index]),
            **public.evidence(WATCH[index], instance=public.INSTANCE[:-2] + str(key)),
        )
        data["items"][0].update(id=key, sku=WATCH[index][1])
        data["extensions"] = {p.FIELD: {"offers": records(fees)}}
        return data


class Choice(unittest.TestCase):
    def setUp(self):
        self.home = (
            Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "watch"
        )
        self.clock = self.enterContext(
            patch.object(p.c, "millis", return_value=public.T)
        )
        self.enterContext(
            patch.object(
                p.sprint,
                "again",
                side_effect=lambda fetch, key: fetch("challenge", key),
            )
        )

    def exercise(self, shop, *, second=False):
        p.begin(self.home, FLAGS, second=second)
        self.clock.return_value = public.BEGAN
        return p.tick(self.home, lambda _: shop)

    def test_zero_before_lookup_is_not_the_final_packing_fee(self):
        shop = Shop([(B, B)])
        r = self.exercise(shop)
        self.assertEqual(shop.picks, [11])
        self.assertEqual(r["alerts"][0]["sku"], "LEAD-B")
        self.assertEqual(len(shop.paths), 5)
        self.assertEqual(r["alerts"][0]["total"], 100000)
        self.assertIsNone(p.pending(self.home))

    def test_credit_does_not_open_a_second_cart_without_a_change(self):
        shop = Shop([(C, C)])
        self.assertEqual(self.exercise(shop, second=True)["spent"], 1)
        self.assertEqual(shop.picks, [12])

    def test_last_check_blocks_lower_without_explicit_permission(self):
        shop = Shop([(B, CLEAR)])
        r = self.exercise(shop)
        self.assertEqual((r["state"], r["alerts"], shop.picks), ("reranked", [], [11]))

    def test_separate_consent_recovers_only_best_and_stops(self):
        shop = Shop([(C, B), (B, B)])
        result = self.exercise(shop, second=True)
        self.assertEqual(shop.picks, [12, 11])
        self.assertEqual(result["spent"], 2)
        self.assertEqual(len(result["traffic"]), 9)
        self.assertEqual([a["sku"] for a in result["alerts"]], ["LEAD-B"])
        self.assertEqual(p.tick(self.home)["state"], "done")
        self.assertEqual(p.stop(self.home)["hide"], [1])

    def test_second_update_cannot_redirect_to_a_new_choice(self):
        shop = Shop([(C, B), (CLEAR, CLEAR)])
        result = self.exercise(shop, second=True)
        self.assertEqual(
            (result["state"], result["alerts"], shop.picks), ("changed", [], [12])
        )
        self.assertEqual(result["spent"], 2)

    def test_never_try_a_third_cart(self):
        shop = Shop([(C, B), (B, CLEAR)])
        result = self.exercise(shop, second=True)
        self.assertEqual(
            (result["state"], result["alerts"], shop.picks), ("reranked", [], [12, 11])
        )

    def test_later_change_irrelevant_to_top_choice(self):
        shop = Shop([(CLEAR, (0, 2200, 0))])
        r = self.exercise(shop, second=True)
        self.assertEqual((r["spent"], r["alerts"][0]["sku"]), (1, "LEAD-A"))

    def test_cost_excludes_all_without_add(self):
        shop = Shop([(NONE, NONE)])
        r = self.exercise(shop, second=True)
        self.assertEqual(
            (r["state"], r["spent"], shop.picks, len(shop.paths)), ("empty", 1, [], 3)
        )

    def test_unexpected_price_does_not_authorize_fallback(self):
        shop = Shop([(CLEAR, CLEAR)])
        shop.charges[10] = 1
        r = self.exercise(shop, second=True)
        self.assertEqual((r["state"], r["spent"], shop.picks), ("above", 1, [10]))

    def test_changed_fee_after_add_suppresses_inconsistent_quote(self):
        shop = Shop([(CLEAR, B)])
        with self.assertRaises(ValueError):
            self.exercise(shop, second=True)
        self.assertIsNone(p.pending(self.home))

    def test_tampered_ranking_cannot_stand_in_for_guest_total(self):
        shop = Shop([(CLEAR, CLEAR)])
        shop.final = lambda d: d["extensions"][p.FIELD]["offers"][0].update(packing=1)
        with self.assertRaises(ValueError):
            self.exercise(shop, second=True)
        self.assertEqual(shop.picks, [10])

    def test_prior_cart_items_rejected_before_submitting_product(self):
        shop = Shop([(CLEAR, CLEAR)])
        shop.before = lambda d: d.update(items=[{}])
        with self.assertRaises(ValueError):
            self.exercise(shop)
        self.assertEqual(shop.picks, [])

    def test_demo(self):
        self.assertEqual(
            demo(),
            {
                "simulation": True,
                "first_on_list": "LEAD-A",
                "packing_added": 2200,
                "sku": "LEAD-B",
                "total": 100000,
                "carts": 1,
                "http": 5,
                "on_restart": "done",
            },
        )
