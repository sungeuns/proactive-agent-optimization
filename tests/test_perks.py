import unittest
from copy import deepcopy

from optional.perk_evidence import SAMPLE
from tools import perks

AT = "2030-02-10T02:59:00Z"


class PerksTest(unittest.TestCase):
    def setUp(self):
        self.notice = perks.read(SAMPLE.parent / "seller.json")
        self.local = perks.read(SAMPLE.parent / "local.json")

    def pick(self):
        return perks.rank(self.notice, self.local, AT)["candidates"]

    def test_visibility(self):
        for typed in [False, True]:
            s = perks.render(self.notice, typed)
            self.assertEqual(perks.parse(s, typed), self.notice)
            self.assertNotIn("ceiling", s)
            self.assertNotIn("allowed", s)
            for body in (
                s + " ",
                s.replace("perk04", "0000", 1),
                s.replace("20000", "25000", 1)
                if typed
                else s.replace("20000", "020000", 1),
                s.replace("Code", "<b>Code</b>"),
                s.replace("110000", "-1", 1),
                s + "\n" + s,
            ):
                with self.assertRaises(ValueError):
                    perks.parse(body, typed)
        self.assertEqual(s + "\n", (SAMPLE.parent / "notice.html").read_text())
        with self.assertRaises(ValueError):
            perks.parse(s.replace('"amount":20000', '"amount":5,"amount":20000'), True)

    def test_minimum_and_cliff(self):
        self.assertEqual(
            self.pick(),
            [
                {"code": "perk04", "estimate": 95000, "discount": 15000, "shipping": 0},
                {
                    "code": "perk03",
                    "estimate": 100000,
                    "discount": 10000,
                    "shipping": 0,
                },
            ],
        )
        self.local["ceiling"] = 105000
        self.assertEqual(self.pick()[2]["code"], "perk01")
        self.notice["coupons"][1]["minimum"] = 110000
        self.assertEqual(self.pick()[0]["estimate"], 85000)
        self.notice["threshold"] = 100001
        self.assertNotIn("perk03", [x["code"] for x in self.pick()])
        self.notice["coupons"][0].update(kind="percent", amount=25)
        self.assertEqual(self.pick()[2]["estimate"], 97500)

    def test_public_scope(self):
        for update in (
            {"sku": 'x"'},
            {"public_approved": False},
            {"allowed": []},
            {"price": True},
            {"threshold": -1},
            {"until": "bad"},
            {"coupons": []},
        ):
            with self.assertRaises(ValueError):
                perks.render(self.notice | update)
        for change in (
            {"free": 1},
            {"amount": 0},
            {"amount": 110000},
            {"kind": "percent", "amount": 100},
            {"minimum": 1.0},
            {"code": "perk02"},
            {"code": "<script>"},
            {"code": "a\n"},
            {"code": "A1"},
            {"max": 150000},
        ):
            doc = deepcopy(self.notice)
            doc["coupons"][0].update(change)
            with self.assertRaises(ValueError):
                perks.render(doc)
        self.notice["coupons"][0].update(kind="percent", amount=13)
        self.notice["price"] = 110001
        with self.assertRaises(ValueError):
            self.pick()

    def test_approval(self):
        for change in (
            {"allowed": []},
            {"allowed": ["cod", "cod"]},
            {"synthetic_approved": False},
            {"sku": "OTHER"},
            {"ceiling": False},
            {"quantity": 2},
        ):
            with self.assertRaises(ValueError):
                perks.rank(self.notice, self.local | change, AT)
        self.local["allowed"] = ["perk03", "perk04"]
        self.notice["coupons"][3]["sku"] = "OTHER"
        self.assertEqual(len(self.pick()), 1)
        self.local["ceiling"] = 99999
        self.assertEqual(self.pick(), [])
        self.assertEqual(perks.rank(self.notice, self.local, AT)["status"], "no_hint")

    def test_exclusive_end(self):
        for end in [self.notice["until"], self.local["expires"]]:
            self.assertEqual(
                perks.rank(self.notice, self.local, end)["status"], "expired"
            )
        self.local["expires"] = AT
        self.assertEqual(perks.rank(self.notice, self.local, AT)["status"], "expired")
