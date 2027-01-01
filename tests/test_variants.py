import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import variants as v
from tools.variant_once import Once, practice, replay

EX = Path(__file__).resolve().parents[1] / "examples/variants"
Q, K = "BED-QUEEN", "BED-KING"
NOW = "2030-02-10T02:59:00Z"


class TestVariants(unittest.TestCase):
    def setUp(self):
        self.doc = v.read(EX / "seller.json")
        self.local = v.read(EX / "local.json")
        self.quotes = v.read(EX / "quotes.json")

    def test_offer_group(self):
        body = (EX / "notice.html").read_text()
        self.assertEqual(body, v.render(self.doc, True) + "\n")
        for linked in False, True:
            public = v.render(self.doc, linked)
            self.assertEqual(v.parse(public), self.doc)
            for attr in self.local.keys() - {"group", "sizes"}:
                self.assertNotIn('"' + attr + '"', public)
        self.assertEqual(
            v.select(self.local, self.doc, NOW),
            {"status": "check_cart", "sku": K, "shipping_known": True},
        )
        self.assertEqual(v.candidates(self.local, self.doc | {"terms": None}), [Q, K])
        self.assertEqual(
            v.select(self.local, self.doc, self.doc["until"]), {"status": "expired"}
        )
        self.doc["items"][2]["stock"] = False
        self.assertEqual(v.select(self.local, self.doc, NOW), {"status": "no_hint"})
        self.assertEqual(
            v.select(self.local | {"expires": NOW}, self.doc, NOW),
            {"status": "expired"},
        )

    def test_reject_ambiguous(self):
        b = v.render(self.doc, True)
        for corrupt in [
            b[:-1],
            b + "\n",
            b.replace("KING", "SINGLE", 1),
            b.replace("96000", "100000", 1),
            b.replace("InStock", "OutOfStock", 1),
            b.replace("In stock", "Sold out", 1),
            b.replace("KING", "Q</p>", 1),
            b.replace("ProductGroup", "Product"),
            b.replace("before", "after", 1).replace("100000", "1", 1),
            b.replace("Revision 2", "Revision 02"),
            b + "<script>",
            b.replace("2030-02-10", "2030-02-30"),
        ]:
            with self.assertRaises(ValueError):
                v.parse(corrupt)
        for bad in [
            {"group": "<a>"},
            {"revision": True},
            {"items": []},
            {"items": self.doc["items"] * 2},
            {"coupon": 1},
            {"terms": {"fee": 0, "minimum": 0, "before_coupon": 1}},
        ]:
            with self.assertRaises(ValueError):
                v.render(self.doc | bad)
        for bad in [
            {"group": "OTHER"},
            {"synthetic_approved": 1},
            {"allowed": [Q, Q]},
            {"sizes": {Q: "KING", K: "QUEEN"}},
            {"allowed": []},
            {"ceiling": False},
        ]:
            with self.assertRaises(ValueError):
                v.candidates(self.local | bad, self.doc)

    def test_ordering_and_proof(self):
        doc = self.doc
        quotes = self.quotes
        self.assertEqual(replay(self.local, doc, quotes, NOW)["receipt"]["sku"], K)
        self.assertIsNone(replay(self.local, doc, quotes[:1], NOW)["receipt"])
        for bad in [
            {"sku": "BED-SINGLE"},
            {"coupon_applied": False},
            {"count": True},
            {"tax": 1},
            {"status": "unavailable"},
            {"discount": 9999},
            {"shipping": -1000},
            {"currency": "USD"},
            {"total": False},
        ]:
            with self.assertRaises(ValueError):
                replay(self.local, doc, [quotes[1] | bad], NOW)
        with self.assertRaises(ValueError):
            replay(self.local, doc, [quotes[1]] * 2, NOW)
        both = [quotes[1], quotes[0] | {"total": 99000}]
        self.assertEqual(replay(self.local, doc, both, NOW)["receipt"]["sku"], K)
        self.assertEqual(
            replay(self.local | {"preference": "priority"}, doc, both, NOW)["receipt"][
                "sku"
            ],
            Q,
        )
        both[1]["total"] = 90000
        self.assertEqual(replay(self.local, doc, both, NOW)["receipt"]["sku"], Q)

    def test_offline_files_must_agree(self):
        self.assertEqual(
            practice(self.local, self.doc, self.quotes, NOW)["first"], "recorded"
        )
        for diff in ({"total": 1}, {"shipping": 15000, "total": 105000}):
            with self.assertRaises(ValueError):
                practice(self.local, self.doc, [self.quotes[1] | diff], NOW)
        self.doc["items"][2]["stock"] = False
        with self.assertRaises(ValueError):
            practice(self.local, self.doc, self.quotes, NOW)

    def test_revision_revocation_and_cutoff(self):
        now = v.stamp(NOW)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "one.db"
            agent = Once(path, lambda: now)
            agent.start(self.local)
            self.assertEqual(agent.decide(self.doc, self.quotes), "behind")
            self.assertEqual(agent.accept(self.doc), "open")
            with self.assertRaises(ValueError):
                agent.accept(self.doc | {"terms": None})
            newer = self.doc | {"revision": 3}
            self.assertEqual(agent.accept(newer), "open")
            self.assertEqual(agent.accept(self.doc), "behind")
            self.assertEqual(agent.decide(self.doc, self.quotes), "behind")
            times = iter((now, v.stamp(newer["until"])))
            self.assertEqual(
                Once(path, lambda: next(times)).decide(newer, self.quotes), "expired"
            )
            self.assertIsNone(agent.receipt())
            end = Once(path, lambda: v.stamp(newer["until"]))
            self.assertEqual(end.accept(newer), "expired")
            self.assertEqual(end.decide(newer, self.quotes), "expired")
            self.assertTrue(agent.revoke())
            self.assertFalse(agent.revoke())
            self.assertEqual(agent.accept(newer), "revoked")
            self.assertEqual(agent.decide(newer, self.quotes), "revoked")
            self.assertIsNone(agent.receipt())

    def test_invalid_batch_leaves_approval_open(self):
        with TemporaryDirectory() as folder:
            agent = Once(Path(folder) / "one.db", lambda: v.stamp(NOW))
            agent.start(self.local)
            agent.accept(self.doc)
            bad = deepcopy(self.quotes)
            bad[0]["sku"] = "BED-SINGLE"
            with self.assertRaises(ValueError):
                agent.decide(self.doc, bad[::-1])
            self.assertIsNone(agent.receipt())
            self.assertEqual(agent.decide(self.doc, self.quotes), "recorded")
            self.assertEqual(agent.decide(self.doc, self.quotes), "complete")
            self.assertFalse(agent.revoke())
