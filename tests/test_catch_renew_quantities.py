"""Replay native WooCommerce guest observations, including the 201 quantity trap."""

import unittest
from copy import deepcopy

from optional import catch_renew_quantities as q


class Quantities(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = q.read()
        cls.raw = cls.data["raw"]
        cls.rows = cls.raw["rows"]
        cls.summary = cls.data["summary"]

    def test_replay_and_counts(self):
        score = q.audit(self.data)
        self.assertEqual(score["n"], 180)
        self.assertEqual(
            score["observed"], {"exact": 74, "waiting": 56, "refused": 42, "changed": 8}
        )
        self.assertEqual(self.summary["empty"]["n"], 96)
        self.assertEqual(self.summary["seeded"]["n"], 84)
        for i in (1, 2, 3):
            self.assertEqual(self.summary[f"plus{i}"]["n"], 60)
        for group in self.summary.values():
            for kind in ("quantity", "without_wait"):
                for metric in group[kind].values():
                    self.assertEqual(sum(metric.values()), group["n"])

    def test_limits_and_carry(self):
        yes = self.summary["all"]["quantity"]
        self.assertEqual(yes["html_total"], yes["api_total"])
        self.assertEqual(yes["api_total"], {"tp": 130, "fp": 0, "tn": 50, "fn": 0})
        self.assertEqual(yes["offer"]["fp"], 38)
        self.assertEqual(yes["offer"]["fn"], 24)
        self.assertEqual(self.summary["seeded"]["quantity"]["api_increment"]["fp"], 10)
        self.assertEqual(self.summary["empty"]["quantity"]["api_increment"]["fp"], 0)
        self.assertEqual(self.summary["reduced"]["quantity"]["api_cached"]["fp"], 26)
        self.assertEqual(self.summary["reduced"]["n"], 132)

    def test_hidden_text_and_offer(self):
        r = self.rows[18]
        self.assertEqual(r["api"]["stock_availability"]["text"], "In stock")
        self.assertIsNone(r["api"]["low_stock_remaining"])
        self.assertEqual(q.Form(r["html"]).bounds, [1, 2, 1])
        self.assertEqual(r["api"]["add_to_cart"]["maximum"], 2)
        self.assertTrue(q.within(r["api"], 2))
        self.assertFalse(q.within(r["api"], 3))
        empty = self.rows[20]
        self.assertEqual(empty["api"]["add_to_cart"]["maximum"], 9999)
        self.assertFalse(q.within(empty["api"], 1))
        self.assertFalse(q.Form(empty["html"]).allowed(1))

    def test_changed_despite_success(self):
        r = self.rows[13]
        self.assertEqual(r["before"]["stock"], 4)
        add = r["carts"][2]
        self.assertEqual(add["q"], 3)
        self.assertEqual(add["result"]["quantity"], 1)
        self.assertEqual(add["result"]["status"], 201)
        self.assertEqual(q.adjudicate(add, r["before"]), "changed")
        self.assertEqual(r["carts"][3]["result"]["error"], "readonly_quantity")

    def test_conflicting_wait(self):
        stats = self.data["explore"]
        self.assertEqual(stats["waiting_badge"], {"absent": 28, "shown": 28})
        self.assertEqual(
            (len(stats["public"]["conflicts"]), stats["public"]["cases"]), (10, 30)
        )
        self.assertEqual(
            (len(stats["cart"]["conflicts"]), stats["cart"]["cases"]), (5, 15)
        )
        a, b = self.rows[21], self.rows[23]
        for field in ("api", "offers"):
            self.assertEqual(a[field], b[field])
        first, last = (v["carts"][2]["result"].copy() for v in (a, b))
        self.assertFalse(first.pop("wait"))
        self.assertTrue(last.pop("wait"))
        self.assertEqual(first, last)
        self.assertFalse(first["badge"])
        self.assertEqual(q.cautious(a["api"], 3), "unknown")
        self.assertEqual(
            stats["cautious"], {"yes": [49, 0], "no": [0, 90], "unknown": [25, 16]}
        )

    def test_nonunit_and_invalid_inputs(self):
        form = q.Form(
            '<form class="cart"><input name="quantity" min="2" step="2" max="6"></form>'
        )
        self.assertEqual(
            [form.allowed(n) for n in range(1, 8)],
            [False, True, False, True, False, True, False],
        )
        with self.assertRaises(ValueError):
            q.Form('<form class="cart"></form>')
        with self.assertRaises(ValueError):
            q.Form('<input name="quantity" min="1">')

    def test_reject_inconsistent_evidence(self):
        for field, value in (
            ("line", "29999"),
            ("quantity", 2),
            ("sku", "OTHER"),
            ("wait", True),
            ("currency", "USD"),
            ("status", 400),
        ):
            with self.subTest(field=field):
                r = deepcopy(self.raw)
                r["rows"][0]["carts"][0]["result"][field] = value
                with self.assertRaises(ValueError):
                    q.analyze(r)
        r = deepcopy(self.raw)
        r["rows"][1]["after"]["orders"] = 1
        with self.assertRaises(ValueError):
            q.analyze(r)
        r = deepcopy(self.raw)
        r["rows"][1]["carts"].pop()
        with self.assertRaises(ValueError):
            q.analyze(r)

    def test_integrity_and_storage(self):
        for key in ("sources", "summary", "explore"):
            tampered = deepcopy(self.data)
            tampered[key] = {}
            with self.assertRaises(ValueError):
                q.audit(tampered)
        for fragment in (
            b"Cart-Token",
            b"shipping_address",
            b"billing_address",
            b"customer_id",
            b"cookie",
            b"nonce",
        ):
            self.assertNotIn(fragment.lower(), q.OUT.read_bytes().lower())


if __name__ == "__main__":
    unittest.main()
