"""The trimmed native baseline must retain every cart check and every selected SKU."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_fields as trial


class NativeControls(unittest.TestCase):
    def test_outgoing_guest_headers(self):
        headers = {"Nonce": "nonce", "Cart-Token": "token"}
        for mode in trial.MODES:
            self.assertEqual(trial.auth({}, 0, mode), {})
            self.assertEqual(
                trial.auth(headers, 1, mode),
                headers if mode == "fields" else {"Cart-Token": "token"},
            )
            with self.assertRaises(ValueError):
                trial.auth({"Nonce": "nonce"}, 2, mode)
        with self.assertRaises(ValueError):
            trial.auth(headers, 0, "combined")

    def test_masks_and_native_paths(self):
        for i, route in enumerate(trial.cart.ROUTES):
            self.assertEqual(trial.target(i, "token"), route)
            path = trial.target(i, "combined")
            self.assertEqual(path, trial.target(i, "fields"))
            self.assertEqual(path, route + "?_fields=" + ",".join(trial.MASKS[i]))
            self.assertEqual(trial.target(i, "mixed"), path if i < 2 else route)
        self.assertTrue(
            {
                "errors",
                "items",
                "coupons",
                "shipping_rates",
                "shipping_address",
                "totals",
                "items_count",
                "needs_shipping",
                "has_calculated_shipping",
            }
            <= set(trial.MASKS[2])
        )

    def test_incomplete_first_or_second_fields_and_errors(self):
        for doc, index in (
            ({"errors": [], "coupons": []}, 0),
            ({"errors": [], "coupons": [], "items": []}, 1),
            ({"errors": ["invalid"], "coupons": [], "items": []}, 0),
        ):
            with self.assertRaises(ValueError):
                trial.assurances(doc, index, "combined")

    def test_reject_backorders_and_amount_mismatch(self):
        item = {
            "backorders_allowed": False,
            "show_backorder_badge": False,
            "prices": {"price": "95000"},
            "totals": {"line_total": "95000"},
            "quantity_limits": {"minimum": 1, "maximum": 2},
        }
        doc = {
            "errors": [],
            "coupons": [],
            "items": [item],
            "needs_shipping": True,
            "has_calculated_shipping": True,
            "totals": {
                "total_price": "99000",
                "total_shipping": "4000",
                "total_items": "95000",
            },
        }
        trial.assurances(doc, 2, "token")
        for key, value in (
            ("backorders_allowed", True),
            ("show_backorder_badge", True),
            ("prices", {"price": "94000"}),
            ("quantity_limits", {"minimum": 2, "maximum": 2}),
        ):
            with self.assertRaises(ValueError):
                trial.assurances(doc | {"items": [item | {key: value}]}, 2, "token")

    def test_charge_headers_not_only_gzip_bytes(self):
        for mode in trial.MODES:
            with self.subTest(mode=mode):
                result = trial.read(mode)
                self.assertEqual(result["checks"], 168)
                self.assertEqual(result["connections"], 30)
                self.assertEqual(result["total"], result["tls"] + 18535)
                self.assertEqual(
                    result["tls"],
                    result["handshake"] + sum(sum(s[-2:]) for s in result["stages"]),
                )
                self.assertGreater(result["total"], 235951)
                self.assertLess(result["total"], 1197721)

    def test_changing_fields_or_shifting_a_header_breaks_comparison(self):
        data = json.loads(trial.output("combined").read_bytes())
        changed = deepcopy(data)
        call = changed["private"]["rows"][0][9][2]
        call[1] -= 1
        call[5] -= 1
        with self.assertRaises(ValueError):
            trial.check(changed, "combined")
        with self.assertRaises(ValueError):
            trial.check(data, "token")
