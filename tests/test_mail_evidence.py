"""Separate plugin-generated messages, redeemed quotes and observed screens."""

import hashlib
import json
import unittest

from optional import mail_bands, mail_cart
from optional import mail_evidence as proof
from tools.price_bands import inspect


def frozen(path, expected):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise AssertionError("Changed measurement")
    return json.loads(raw)


class MailProof(unittest.TestCase):
    def setUp(self):
        self.data = frozen(
            proof.run.REPORT,
            "969d6051c7cf8ef7f301c57748fca9f3a292cf9bd8b241f2838a2c46cdd28829",
        )
        self.rows = {r["case"]: r for r in self.data["trials"]}

    def test_screen_and_independent_pricing(self):
        totals, calls = proof.verify(self.data)
        self.assertEqual(
            [totals[k]["shown"] for k in proof.run.LANES], [5, 7, 11, 10, 9, 12, 12, 15]
        )
        self.assertEqual(
            [totals[k]["saved"] for k in proof.run.LANES],
            [5, 7, 12, 10, 10, 14, 14, 15],
        )
        self.assertEqual(
            [totals[k]["checks"] for k in proof.run.LANES],
            [12, 14, 20, 17, 17, 15, 15, 23],
        )
        self.assertTrue(all(v["eligible"] == 15 for v in totals.values()))
        self.assertEqual(calls["tasks"], 30)
        self.assertEqual(calls["mail110_accepted"], 14)
        self.assertEqual(calls["reject"], 2)
        self.assertEqual(sum(a["samples"] for a in totals.values()), 28720)
        self.assertLessEqual(calls["max_gap"], 100)

    def test_held_worker_preserves_live_page(self):
        for k, started, n in [("no_worker", 0, 0), ("schedule", 1, 2)]:
            row = self.rows[k]["stages"][0]
            self.assertEqual(row["source"]["start"], [1, started])
            self.assertEqual(len(row["source"]["calls"]), n)
            self.assertEqual(row["ref"][-1]["total"], 90000)
            self.assertEqual(row["rows"]["each"]["decision"], "recorded")
        gone = self.rows["gone"]["stages"]
        self.assertEqual([s["source"]["tasks"] for s in gone], [[2, 0], [2, 2]])
        self.assertTrue(all(not s["source"]["calls"] for s in gone))

    def test_rejected_mail_and_user_revocation(self):
        msg = self.rows["reject"]["stages"][0]["source"]
        self.assertEqual(msg["states"], ["notified", "notified"])
        self.assertEqual([v[-1] for v in msg["calls"]], [False, False])
        self.assertFalse(self.rows["reject"]["inbox"]["mail110"])
        self.assertEqual(
            self.rows["withdraw"]["stages"][1]["rows"],
            {key: {"entry": "revoked"} for key in proof.run.LANES},
        )

    def test_disagreement_cannot_be_counted_as_a_success(self):
        self.rows["terms"]["stages"][1]["ref"][2]["total"] -= 1
        with self.assertRaises(ValueError):
            proof.verify(self.data)

    def test_missing_approval_or_wrong_pixel_score(self):
        self.rows["equal"]["screens"]["markup"]["score"]["confirmed"] = True
        with self.assertRaises(ValueError):
            proof.verify(self.data)
        self.rows["equal"]["screens"]["markup"]["score"]["confirmed"] = False
        self.rows["equal"]["stages"][0]["rows"]["each"]["entry"] = "revoked"
        with self.assertRaises(ValueError):
            proof.verify(self.data)


class BandTrials(unittest.TestCase):
    def test_two_unknowns(self):
        rules = {
            "first": 1,
            "last": 10000,
            "cap": 920,
            "minimum": 1000,
            "before_coupon": None,
            "fee": 200,
            "coupon": {"bps": 1000},
            "choice": "required",
        }
        values = [799, 800, 801, 880, 999, 1000, 1022, 1023]

        def try_at(credit):
            return inspect(
                {"rules": rules | {"other_eligible": credit}, "prices": values}
            )["steps"]

        self.assertEqual(
            try_at(0),
            ["quote", "quote", "wait", "wait", "wait", "quote", "quote", "wait"],
        )
        self.assertEqual(try_at(200), ["quote"] * 7 + ["wait"])
        with self.assertRaises(ValueError):
            try_at(True)

    def test_public_and_cart_replays(self):
        data = frozen(
            mail_bands.RESULT,
            "58a48835b384d51c31518a571b2d10c92b22213bce308d9b48e3913d40104001",
        )
        follow = frozen(
            mail_cart.RESULT,
            "baa9747f1999f80da7d06cf88ab6201e7491d3ad5e3b12555fbf9d9b88ac6311",
        )
        mail_bands.verify(data)
        mail_cart.verify(follow)
        switch = data["2026-08"]["cases"]["switch"]
        self.assertEqual(
            switch["both"], {"first": 17082, "found": 17082, "checks": 35193}
        )
        self.assertEqual(follow["2026-08"]["local"]["first"], 19326)
        follow["2026-08"]["local"]["first"] -= 1
        with self.assertRaises(ValueError):
            mail_cart.verify(follow)
        switch["possible"]["checks"] -= switch["possible"]["checks"]
        with self.assertRaises(ValueError):
            mail_bands.verify(data)

    def test_constant_price_gets_new_delivery_terms(self):
        line = [1050] * 17
        first, _, hits = mail_bands.walk(line, "switch")
        self.assertEqual(first, 23)
        self.assertNotIn("move", hits)
        self.assertEqual(hits["both"], 23)
        self.assertEqual(hits["late"], 24)
        self.assertEqual(hits["three"], 24)
        self.assertEqual(mail_bands.walk(line, "fixed")[2], {})
        self.assertEqual(mail_bands.walk([1050] + [0] * 16, "switch")[2], {})

    def test_personal_basket_change(self):
        _, won, first = mail_cart.replay([960] * 17)
        self.assertEqual(first, 23)
        self.assertEqual(won, {"local": 23, "possible": 23, "late": 24})
