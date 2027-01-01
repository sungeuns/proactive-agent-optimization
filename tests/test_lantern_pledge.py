"""Verify the offline decision boundary independently of any store evidence."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern import pledge as demo
from tools import lantern_pledge as guard


class Pledge(unittest.TestCase):
    def setUp(self):
        self.candidate = {
            "sku": "TEA-51×2 + TEA-52×1",
            "coupon": demo.shop.SALE.code,
            "krw": 297700,
            "without": 312700,
            "until": demo.ISSUED + 28000,
        }
        self.receipt, self.args = demo.inputs(self.candidate, "P00012")

    def test_plain_and_held_after_reopen_in_both_formats(self):
        ok = ("show", 297700, "within")
        wrong = ("show", 302700, "over")
        for name, plain, held in (
            ("stable", ok, ok),
            ("restore", wrong, ("show", 297700, "over")),
            ("expired", wrong, ("expired", 302700, "over")),
            ("denied", ok, ("unverified", 297700, "within")),
        ):
            for mode in ("html", "json"):
                with self.subTest(name=name, mode=mode):
                    self.assertEqual(demo.exercise(mode, name, False), plain)
                    self.assertEqual(demo.exercise(mode, name, True), held)

    def test_no_cart_reopen_after_withdrawal_or_change(self):
        with patch.object(
            demo, "amount", side_effect=AssertionError("unapproved read")
        ):
            for mode in ("html", "json"):
                for held in (False, True):
                    self.assertEqual(
                        demo.exercise(mode, "withdrawn", held),
                        ("withdrawn", None, None),
                    )
                    self.assertEqual(
                        demo.exercise(mode, "changed", held), ("recheck", None, None)
                    )

    def test_receipt_checks_every_field_before_showing(self):
        self.assertEqual(guard.decide(self.receipt, **self.args), "show")
        for name in self.receipt:
            stripped = self.receipt.copy()
            del stripped[name]
            with self.subTest(missing=name):
                self.assertEqual(guard.decide(stripped, **self.args), "unverified")
        for name, value in (
            ("policy", "cart-cap-v2"),
            ("request", "P00013"),
            ("code", "WAVE0000"),
            ("country", "US"),
            ("currency", "USD"),
            ("price", 297699),
            ("price", 297700.0),
            ("basket", [["TEA-51", 2], ["TEA-52", True]]),
            ("basket", [["TEA-51", 2], ["TEA-52", 1.0]]),
            ("basket", [["TEA-51", 1], ["TEA-52", 2]]),
            ("basket", [["TEA-51", 2], ["TEA-53", 1]]),
            ("basket", [["TEA-51", 2]]),
            ("basket", list(reversed(self.receipt["basket"]))),
            ("basket", [["TEA-51", 2], None]),
            ("extra", "ignored"),
            ("issued", True),
            ("until", self.receipt["until"] + 1),
            ("until", self.receipt["until"] - 1),
        ):
            with self.subTest(field=name, value=value):
                self.assertEqual(
                    guard.decide(self.receipt | {name: value}, **self.args),
                    "unverified",
                )
        for response in (None, [], False, "", 1):
            self.assertEqual(guard.decide(response, **self.args), "unverified")

    def test_candidate_and_host_binding(self):
        for key, value in (
            ("coupon", "AAAB1234"),
            ("sku", "TEA-51×3 + TEA-52×1"),
            ("without", 312701),
            ("krw", 297699),
            ("until", True),
            ("price", 297700),
        ):
            self.assertEqual(
                guard.decide(
                    self.receipt,
                    **(self.args | {"candidate": self.candidate | {key: value}}),
                ),
                "unverified",
            )
        for key, value in (
            ("request", "P00099"),
            ("request", None),
            ("candidate", {}),
            ("cap", 297699),
            ("cap", True),
            ("cap", 297700.0),
        ):
            self.assertEqual(
                guard.decide(self.receipt, **(self.args | {key: value})), "unverified"
            )
        for invalid in ("", "P123", "P123456", "p00001", "P00000\n"):
            self.assertEqual(
                guard.decide(
                    self.receipt | {"request": invalid},
                    **(self.args | {"request": invalid}),
                ),
                "unverified",
            )
        for invalid in ("", "aaab1234", "AAAB123", None):
            candidate = self.candidate | {"coupon": invalid}
            self.assertEqual(
                guard.decide(
                    self.receipt | {"code": invalid},
                    **(self.args | {"candidate": candidate}),
                ),
                "unverified",
            )

    def test_positive_permission_and_identity_are_required(self):
        for value in (False, 1, None, "yes", 0):
            for response in (None, self.receipt):
                self.assertEqual(
                    guard.decide(
                        response,
                        **(self.args | {"permitted": value, "unchanged": False}),
                    ),
                    "withdrawn",
                )
                self.assertEqual(
                    guard.decide(response, **(self.args | {"unchanged": value})),
                    "recheck",
                )

    def test_expiration_requires_both_clocks_to_leave_display_margin(self):
        for wall, monotonic, state in (
            (4400, 4400, "show"),
            (4401, 4401, "expired"),
            (4401, 4400, "expired"),
            (4400, 4401, "expired"),
            (5000, 5000, "expired"),
            (39, 800, "unverified"),
            (800, 38, "unverified"),
            (800, 39, "show"),  # one ms of tick rounding is allowed
        ):
            with self.subTest(wall=wall, monotonic=monotonic):
                evidence = self.args | {
                    "now": demo.ISSUED + wall,
                    "elapsed": monotonic + 100,
                }
                self.assertEqual(guard.decide(self.receipt, **evidence), state)
        for key in ("start", "finish", "now", "elapsed"):
            for value in (None, True, -1, 0.5):
                self.assertEqual(
                    guard.decide(self.receipt, **(self.args | {key: value})),
                    "unverified",
                )

    def test_issue_must_fall_inside_the_original_call(self):
        for issued in (self.args["start"] - 1, self.args["finish"] + 1):
            changed = self.receipt | {"issued": issued, "until": issued + 5000}
            self.assertEqual(guard.decide(changed, **self.args), "unverified")

    def test_coupon_can_shorten_but_never_extend_the_exception(self):
        for life, expected in ((1400, "show"), (1399, "expired"), (599, "unverified")):
            end = demo.ISSUED + life
            args = self.args | {"candidate": self.candidate | {"until": end}}
            self.assertEqual(
                guard.decide(self.receipt | {"until": end}, **args), expected
            )
            self.assertEqual(guard.decide(self.receipt, **args), "unverified")

    def test_reopen_has_no_fallback_to_the_old_price(self):
        cfg = {"permitted": True, "same_cart": True, "amount": 297700, "cap": 297700}
        self.assertEqual(guard.reopen(**cfg), "within")
        self.assertEqual(guard.reopen(**(cfg | {"amount": 297701})), "over")
        self.assertEqual(guard.reopen(**(cfg | {"amount": 302700})), "over")
        for key in ("amount", "cap"):
            for value in (None, -1, "297700", 297700.0, True):
                self.assertEqual(guard.reopen(**(cfg | {key: value})), "recheck")
        self.assertEqual(guard.reopen(**(cfg | {"amount": 0})), "recheck")
        for value in (False, 1, None):
            self.assertEqual(guard.reopen(**(cfg | {"same_cart": value})), "recheck")
            self.assertEqual(guard.reopen(**(cfg | {"permitted": value})), "withdrawn")


if __name__ == "__main__":
    unittest.main()
