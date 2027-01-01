"""Reconcile actual isolated callbacks with carts, current API and saved checks."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_hook as hook

A, B = hook.SKUS


class MerchantCaptureTest(unittest.TestCase):
    def test_pinned_observations_and_real_device_replay(self):
        result = hook.grade(hook.read())
        self.assertEqual(result["carts"], 14)
        self.assertEqual(result["product_gets"], 10)
        self.assertEqual(result["product_callbacks"], 8)
        self.assertEqual(result["reloaded_matches"], 8)
        self.assertEqual(result["hook_matches"], 8)
        self.assertEqual(result["unchanged_callbacks"], 2)
        self.assertEqual((result["shipping_callbacks"], result["fee_carts"]), (2, 4))
        self.assertEqual(result["eligible"], 6)
        for mode, found, same, rejected, mismatch in (
            ("callback", 4, 3, 1, 1),
            ("latest", 2, 3, 0, 2),
            ("fee_check", 6, 5, 0, 0),
        ):
            row = result["arms"][mode]
            self.assertEqual(
                (row["windows"], row["found"], row["missed"], row["wrong"]),
                (5, found, 6 - found, 0),
            )
            self.assertEqual(
                (row["identical"], row["rejected"], row["ordinal_mismatch"]),
                (same, rejected, mismatch),
            )
        cases = result["cases"]
        for arm in hook.ARMS:
            self.assertEqual(cases["drop"]["arms"][arm]["found"], 2)
            self.assertEqual(cases["unchanged"]["arms"][arm]["rows"], 0)
        self.assertEqual(cases["fee_up"]["arms"]["callback"]["rejected"], 1)
        self.assertEqual(cases["fee_return"]["arms"]["callback"]["ordinal_mismatch"], 1)
        self.assertEqual(cases["return"]["arms"]["latest"]["ordinal_mismatch"], 1)

    def test_interior_capture_does_not_depend_on_cart_or_on_later_store_read(self):
        steps = hook.observed(hook.read())[0][2:5]
        expected = [
            (steps[1]["at"], A, 99000, 124000),
            (steps[1]["at"], B, 98000, 124000),
            (steps[2]["at"], A, 124000, 99000),
            (steps[2]["at"], B, 124000, 98000),
        ]
        self.assertEqual(hook.journal("latest", steps), [])
        steps[1]["totals"].clear()
        steps[2]["latest"].clear()
        for arm in ("callback", "fee_check"):
            self.assertEqual(hook.journal(arm, steps), expected)

    def test_shipping_repair_uses_carts_only_when_setting_changed(self):
        steps = hook.observed(hook.read())[0][4:]
        for arm in ("callback", "latest"):
            self.assertEqual(hook.journal(arm, steps), [])
        self.assertEqual(
            hook.journal("fee_check", steps),
            [
                (steps[1]["at"], A, 99000, 102000),
                (steps[1]["at"], B, 98000, 101000),
                (steps[2]["at"], A, 102000, 99000),
                (steps[2]["at"], B, 101000, 98000),
            ],
        )
        steps[1]["shipping"] = False
        self.assertEqual(hook.journal("fee_check", steps), [])

    def test_bad_chronology_prices_events_and_pins_are_rejected(self):
        doc = hook.read()
        for keys, bad in (
            ((1, "edit", 1, "products", 0, "unit"), 98000),
            ((2, "edit", 1, "products", 0, "stored"), 95001),
            ((3, "edit", 1, "products", 0, "at"), 1),
            ((4, "latest", 1, "units", A), 120000),
            ((5, "edit", 1, "shipping", 0, "new"), 4000),
            ((5, "carts", B, 1, "fee"), 4000),
            ((6, "carts", B, 1, "stock"), False),
        ):
            altered = deepcopy(doc)
            target = altered["rows"]
            for key in keys[:-1]:
                target = target[key]
            target[keys[-1]] = bad
            with self.assertRaises(ValueError):
                hook.grade(altered)
        original = hook.FILE.read_bytes()
        with patch.object(hook, "FILE") as damaged:
            damaged.read_bytes.return_value = original + b" "
            with self.assertRaises(ValueError):
                hook.read()
