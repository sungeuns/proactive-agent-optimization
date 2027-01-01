"""Behavioral checks for local intent, merchant evidence and private cart confirmation."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_firstbasket as study
from optional import catch_renew_firstbasket_confirm as after
from optional import catch_renew_firstbasket_cost as cost
from tools import offerwatch_renew_firstbasket_confirm as confirm

cli, watch = confirm.cli, confirm.watch
book, cart = cli.relay, watch.cart
T = 1900000030
NAMES = ["ITEM-0", "ITEM-1"]
LIMIT = 110000


def clock():
    return T * 1000


def example():
    currency = {"currency_code": "KRW", "currency_minor_unit": 0}
    address = {"postcode": "04524", "country": "KR"}
    items = []
    for i, (name, p) in enumerate(zip(NAMES, ("60000", "50000"), strict=True)):
        items.append(
            {
                "key": "row" + str(i),
                "sku": name,
                "id": 100 + i,
                "type": "simple",
                "catalog_visibility": "visible",
                "quantity": 1,
                "parent_item_key": None,
                "variation": [],
                "item_data": [],
                "quantity_limits": {"minimum": 1, "maximum": 8, "multiple_of": 1},
                "low_stock_remaining": None,
                "backorders_allowed": False,
                "show_backorder_badge": False,
                "prices": currency | {"price": p},
                "totals": currency
                | {
                    "line_total": p,
                    "line_subtotal": p,
                    "line_subtotal_tax": "0",
                    "line_total_tax": "0",
                },
            }
        )
    rate = currency | {
        "selected": True,
        "method_id": "free_shipping",
        "price": "0",
        "taxes": "0",
    }
    package = {
        "destination": address.copy(),
        "items": [{"key": i["key"], "quantity": 1} for i in items],
        "shipping_rates": [rate],
    }
    zero = {
        k: "0"
        for k in (
            "total_items_tax",
            "total_fees",
            "total_fees_tax",
            "total_discount",
            "total_discount_tax",
            "total_shipping_tax",
            "total_tax",
            "total_shipping",
        )
    }
    return {
        "items_count": 2,
        "items": items,
        "needs_shipping": True,
        "has_calculated_shipping": True,
        "coupons": [],
        "fees": [],
        "errors": [],
        "shipping_rates": [package],
        "shipping_address": address,
        "totals": currency
        | zero
        | {"total_items": "110000", "total_price": "110000", "tax_lines": []},
    }


class Basket(unittest.TestCase):
    def setUp(self):
        self.d = cli.demo()

    def evaluate(self, doc=None, names=NAMES, reg=1, limit=LIMIT, now=T):
        return book.evaluate(doc or self.d, names, reg, limit, "either", now)

    def test_discount_is_joint(self):
        self.assertEqual(self.evaluate(book.cut(self.d, 2))["current"]["total"], 114999)
        self.assertEqual(self.evaluate()["reason"], "both")
        self.assertIsNone(self.evaluate(limit=109999)["reason"])
        self.assertIsNone(self.evaluate(reg=3)["reason"])
        self.assertIsNone(self.evaluate(reg=4)["reason"])
        self.assertEqual(self.evaluate(now=T + 89)["reason"], "both")
        self.assertIsNone(self.evaluate(now=T + 90)["reason"])
        with self.assertRaises(ValueError):
            self.evaluate(now=T - 1)

    def test_missing_is_not_out(self):
        self.assertIsNone(self.evaluate(names=["ITEM-6", "ITEM-7"])["reason"])
        self.assertEqual(self.evaluate(names=["ITEM-6", "ITEM-9"])["reason"], "restock")
        self.assertEqual(
            self.evaluate(book.cut(self.d, 2), ["ITEM-6", "ITEM-7"])["current"],
            {"state": "unknown"},
        )

    def test_explicit_selection(self):
        self.assertEqual(book.selection(NAMES[::-1]), NAMES)
        for names in [
            [],
            NAMES[:1],
            NAMES * 2,
            ["a", "?"],
            ["s" + str(i) for i in range(11)],
        ]:
            with self.assertRaises(ValueError):
                self.evaluate(names=names)

    def test_only_shipping_changes(self):
        doc = None
        for j, n in enumerate([110000, 110001, 110000]):
            doc = book.observe(
                doc, cli.samples()[0], 5000, n, T - 2 + j, "test", "day", T + 1
            )
        self.assertEqual(doc["frames"][-1][-1], [])
        self.assertEqual(self.evaluate(doc)["reason"], "discount")
        self.assertEqual(self.evaluate(doc, reg=3)["reason"], None)

    def test_same_evidence(self):
        html = cli.tables.render(self.d)
        self.assertEqual(cli.tables.parse(html), self.d)
        for text in [html[:-1], html + " ", html.replace("품절", "")]:
            with self.assertRaises(ValueError):
                cli.tables.parse(text)
        for after_seq in range(5):
            part = book.packet(self.d, after_seq)
            for saved in range(max(after_seq, 1), 5):
                self.assertEqual(book.merge(book.cut(self.d, saved), part), self.d)

    def test_cart(self):
        q = self.evaluate()["current"]
        self.assertEqual(cart.verify(book.encode(example()), q, LIMIT), LIMIT)
        for path, change in [
            (["errors"], ["out"]),
            (["coupons"], [{"amount": "3000"}]),
            (["items", 1, "sku"], NAMES[0]),
            (["items", 0, "id"], 101),
            (["items", 1, "quantity"], 2),
            (["items", 0, "key"], "row1"),
            (["items", 0, "prices", "price"], "060000"),
            (["items", 1, "is_in_stock"], False),
            (["items", 0, "backorders_allowed"], True),
            (["items", 0, "quantity_limits", "multiple_of"], 2),
            (["totals", "total_price"], "109999"),
            (["totals", "currency_code"], "USD"),
            (["totals", "total_tax"], "1"),
            (["totals", "total_discount"], "1"),
            (["shipping_rates", 0, "items", 0, "key"], "row1"),
            (["shipping_rates", 0, "destination", "postcode"], "04525"),
            (["shipping_rates", 0, "shipping_rates", 0, "method_id"], "flat_rate"),
        ]:
            changed = parent = example()
            for name in path[:-1]:
                parent = parent[name]
            parent[path[-1]] = change
            with self.assertRaises(ValueError, msg=str(path)):
                cart.verify(book.encode(changed), q, LIMIT)

    def test_partial_product_read(self):
        expected = self.evaluate()["current"]["items"]
        cart.products(book.encode(cli.samples()[-1]), expected)
        for rows in [cli.samples()[1], cli.samples()[2], cli.samples()[-1][1:]]:
            with self.assertRaises(ValueError):
                cart.products(book.encode(rows), expected)


class Life(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "buyer.db"
        self.doc = cli.demo()
        self.start = book.cut(self.doc, 1)
        self.assertEqual(
            watch.start(self.db, self.start, NAMES, LIMIT, "either", clock)["action"],
            "observing",
        )
        self.calls = []

    def ready(self):
        self.assertEqual(
            watch.receive(self.db, book.packet(self.doc, 1), clock)["reason"], "both"
        )

    def host(self, op, data):
        self.calls.append(op)
        if op == "products":
            self.query = data["path"]
            return book.encode(cli.samples()[-1])
        if op in ("cart", "final_cart"):
            return book.encode(example())
        if op == "lookup":
            self.assertEqual(data, {"ticket": self.receipt["ticket"]})
            return self.receipt
        self.assertEqual(op, "show")
        self.receipt = {
            k: data[k] for k in ("ticket", "skus", "seq", "reason", "total")
        } | {"shown_ms": clock()}
        return self.receipt.copy()

    def test_cancel(self):
        watch.cancel(self.db)
        self.assertEqual(
            watch.receive(self.db, self.doc, clock), {"action": "cancelled"}
        )
        self.assertEqual(
            confirm.confirm(self.db, self.host, clock=clock), {"action": "cancelled"}
        )
        self.assertEqual(self.calls, [])
        self.assertEqual(watch.load(self.db), {"active": False})

    def test_no_rewrite(self):
        prior = watch.load(self.db)
        for part in (
            self.doc | {"until": 1},
            book.packet(self.doc, 2),
            book.packet(self.doc, 1) | {"base": "bad"},
        ):
            with self.assertRaises(ValueError):
                watch.receive(self.db, part, clock)
        self.assertEqual(prior, watch.load(self.db))
        with self.assertRaises(FileExistsError):
            watch.start(self.db, self.doc, NAMES, LIMIT, "either", clock)

    def test_follow(self):
        path = self.db.with_name("store")
        path.write_bytes(b"{}")

        def pause(_):
            path.write_bytes(book.encode(self.doc))

        with patch.object(watch, "now", clock):
            self.assertEqual(
                [s["action"] for s in cli.follow(self.db, path, 1, 5, pause)],
                ["hold", "check_cart"],
            )

    def test_confirm(self):
        self.ready()
        self.assertEqual(
            confirm.confirm(self.db, self.host, clock=clock)["total"], LIMIT
        )
        self.assertNotIn("include=", self.query)
        self.assertEqual(
            watch.review(self.db, self.host, clock=clock), {"action": "done"}
        )
        self.assertEqual(self.calls, ["products", "cart", "final_cart", "show"])

    def test_opt_in(self):
        self.ready()
        self.assertEqual(watch.review(self.db, self.host, True, clock)["total"], LIMIT)
        self.assertIn("&include=100,101", self.query)
        self.assertEqual(self.calls, ["products", "cart", "show"])

    def test_recover(self):
        self.ready()

        def stop(op, data):
            answer = self.host(op, data)
            return None if op == "show" else answer

        self.assertEqual(
            confirm.confirm(self.db, stop, clock=clock)["action"], "pending"
        )
        correct = self.receipt.copy()
        for change in [
            {"total": 1},
            {"seq": 5},
            {"skus": NAMES[::-1]},
            {"reason": "discount"},
            {"shown_ms": clock() + 2500},
        ]:
            self.receipt = correct | change
            with self.assertRaises(ValueError):
                confirm.confirm(self.db, self.host, clock=lambda: clock() + 3000)
        self.receipt = correct
        self.assertEqual(
            confirm.confirm(self.db, self.host, clock=lambda: clock() + 3000)["total"],
            LIMIT,
        )
        self.assertEqual(self.calls.count("show"), 1)
        self.assertEqual(self.calls.count("lookup"), 6)

    def test_expired_in_cart(self):
        self.ready()
        times = iter([clock(), clock(), clock() + 2500])
        with self.assertRaises(ValueError):
            confirm.confirm(self.db, self.host, clock=lambda: next(times))
        self.assertEqual(self.calls, ["products", "cart"])

    def test_withdraw_during_confirmation(self):
        self.ready()

        def withdraw(op, data):
            if op == "final_cart":
                watch.cancel(self.db)
            return self.host(op, data)

        with self.assertRaises(ValueError):
            confirm.confirm(self.db, withdraw, clock=clock)
        self.assertNotIn("show", self.calls)
        self.assertEqual(watch.load(self.db), {"active": False})

    def test_changed_in_queue(self):
        self.ready()

        def changed(op, data):
            if op == "final_cart":
                return book.encode(example() | {"errors": ["sold out"]})
            return self.host(op, data)

        with self.assertRaises(ValueError):
            confirm.confirm(self.db, changed, clock=clock)
        self.assertNotIn("show", self.calls)
        self.assertEqual(watch.status(watch.load(self.db), clock())["action"], "lookup")

        def never_shown(op, data):
            if op == "lookup":
                return None
            return self.host(op, data)

        self.assertEqual(
            confirm.confirm(self.db, never_shown, clock=clock)["total"], LIMIT
        )


class Evidence(unittest.TestCase):
    def test_frozen(self):
        r = study.check()["total"]
        self.assertEqual(
            [r[k]["complete"] for k in study.live.MODES], [2, 10, 10, 4, 8]
        )
        self.assertEqual(cost.check()["total"]["10"]["common"]["combinedGzip"], 3568)
        self.assertEqual(after.check()["total"]["confirm-last"]["stale"], 2)

    def test_corrupt(self):
        d = study.frozen()
        d["stores"][0]["editions"][1]["witness"][0][-2][3] -= 1
        with self.assertRaises(ValueError):
            study.summarize(d)
        d = after.frozen()
        for idx in [1, 2, 5, 6]:
            changed = deepcopy(d)
            changed["stores"][0]["cases"][idx]["calls"][0]["changed"] = 0
            with self.assertRaises(ValueError):
                after.summarize(changed)
