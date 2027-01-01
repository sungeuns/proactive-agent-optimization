"""A single item can have a known class charge while another has no rate."""

import json
from copy import deepcopy
from unittest import TestCase

from optional import patience_partial as trial


class PartialTest(TestCase):
    def setUp(self):
        self.row = trial.load(trial.store.DATA, trial.PIN)["cases"]["no_rate"]
        self.public = self.row["api"]
        self.settings = self.row["final"]["settings"]
        self.table = self.settings["methods"][0]["settings"]

    def test_replay(self):
        d = trial.report()
        self.assertEqual(d, json.loads(trial.OUT.read_bytes()))
        self.assertEqual((d["knownFees"], d["measuredCarts"]), (32, 36))
        for policy, passes, calls, empty in [
            ("refresh", 56, 66, 2),
            ("in_order", 57, 66, 3),
            ("known_first", 60, 66, 0),
            ("initial_known_first", 48, 60, 0),
        ]:
            r = d["primary"][policy]
            self.assertEqual(
                [
                    r[k]
                    for k in (
                        "schedules",
                        "opportunities",
                        "confirmed",
                        "attempts",
                        "unavailable",
                    )
                ],
                [72, 60, passes, calls, empty],
            )
        for name, s in d["cases"].items():
            if name != "no_rate":
                self.assertEqual(s["known_first"], s["refresh"])
            if name in ("waived_late", "fee_late"):
                self.assertEqual(s["initial_known_first"]["confirmed"], 0)
        self.assertEqual(d["cases"]["no_rate"]["known_first"]["picks"], [1] * 6)
        self.assertEqual(d["separateBlankRate"]["known_first"]["picks"], [2] * 6)
        self.assertEqual(d["cases"]["island"]["known_first"]["attempts"], 6)

    def test_reorders_do_not_change_class_identity_and_input_is_untouched(self):
        self.settings["products"].reverse()
        before = deepcopy(self.settings)
        self.assertIsNone(trial.lab.estimate(self.public, self.settings))
        self.assertEqual(
            trial.partial(self.public[::-1], self.settings), [None, 2501, 2500]
        )
        self.assertEqual(before, self.settings)

    def test_zero_blank_and_free_threshold(self):
        self.table["class_cost_16"]["value"] = "0"
        self.table["class_cost_17"]["value"] = ""
        self.assertEqual(trial.partial(self.public, self.settings), [0, None, None])
        self.table["class_cost_16"]["value"] = "9000"
        self.settings["methods"][1]["settings"]["min_amount"]["value"] = "97500"
        self.assertEqual(trial.partial(self.public, self.settings), [0, None, None])

    def test_no_exceptions_for_unsupported_inputs(self):
        for path, bad in [
            (("methods", 0, "settings", "class_cost_16", "value"), "1 * [qty]"),
            (("methods", 0, "settings", "cost", "value"), " "),
            (("methods", 0, "settings", "tax_status", "value"), "taxable"),
            (("methods", 1, "settings", "requires", "value"), "coupon"),
            (("hide", "value"), "no"),
            (("products", 0, "price"), "97499"),
            (("products", 1, "sku"), "mismatched"),
            (("products", 2, "virtual"), True),
            (("locations", 0, "type"), "postcode"),
            (("zones",), [{"id": 1}, {"id": 2}]),
        ]:
            data = deepcopy(self.settings)
            node = data
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = bad
            self.assertIsNone(trial.partial(self.public, data), path)
        del self.table["class_cost_16"]
        self.assertIsNone(trial.partial(self.public, self.settings))

    def test_unknown_is_still_checked_if_alone_and_known_ties_follow_order(self):
        order = [2, 1, 0]
        self.assertEqual(trial.choose(self.public, None, order, True), 2)
        self.assertEqual(trial.choose(self.public, [2501, 2501, None], order, True), 2)
        self.assertEqual(trial.choose(self.public, [0, 2500, None], order, True), 1)
        self.public[2][2] = 100001
        self.assertIsNone(trial.choose(self.public, [2501, 2501, None], order, True))

    def test_counterexample_if_the_known_charge_goes_stale_and_unknown_is_waived(self):
        # Deliberate label perturbation only. Never included in replay scores.
        carts = deepcopy(self.row["receipts"])
        carts[0].update(
            shipping=2501, total=100001, shown=100001, rates=[["flat_rate", 2501, True]]
        )
        carts[2].update(
            shipping=0, total=97500, shown=97500, rates=[["free_shipping", 0, True]]
        )
        r = trial.replay(self.public, self.settings, carts)
        self.assertEqual(r["known_first"]["confirmed"], 0)
        self.assertEqual(r["refresh"]["confirmed"], 2)
        self.assertEqual(r["in_order"]["confirmed"], 3)
