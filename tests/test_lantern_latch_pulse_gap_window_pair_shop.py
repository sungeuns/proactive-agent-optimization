"""Offline regrading and independent checks of the paired private screen traces."""

import json
import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_pair_shop as shop


class PairShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(shop.run, "measure", side_effect=AssertionError):
            cls.doc = shop.read()
            cls.result = shop.grade(cls.doc)
        cls.rows = {row["case"]: row for row in cls.doc["cases"]}

    def test_all_callbacks_and_pixel_observations_agree_on_exactly_one_role(self):
        visible = {
            "online": "primary",
            "backup": "backup",
            "early": "backup",
            "ambiguous": "primary",
        }
        for method in ("current", "history"):
            expected = visible | ({"return": "backup"} if method == "history" else {})
            for name, row in self.rows.items():
                with self.subTest(method=method, name=name):
                    callbacks = [
                        call["role"]
                        for cycle in row["rounds"]
                        for stage in ("first", "retry", "renew")
                        if stage in cycle
                        for call in cycle[stage][method]["notify"]
                    ]
                    self.assertEqual(
                        callbacks, [expected[name]] if name in expected else []
                    )
                    for role in ("primary", "backup"):
                        screen = row["screens"][f"{method}_{role}"]
                        seen = [
                            (a, b)
                            for a, k, b in screen["samples"]
                            if k == "SKU0000=99000"
                        ]
                        self.assertEqual(bool(seen), expected.get(name) == role)
                        if seen:
                            self.assertGreaterEqual(seen[-1][0] - seen[0][1], 3000)
                            packet = json.loads(
                                row["rounds"][0]["packets"][method]["raw"]
                            )
                            self.assertLess(
                                seen[-1][1], min(packet["firm"], packet["sale"])
                            )

    def test_common_cart_and_visible_ledger(self):
        for name, row in self.rows.items():
            for cycle in row["rounds"]:
                current, history = (
                    json.loads(cycle["packets"][m]["raw"])
                    for m in ("current", "history")
                )
                self.assertEqual(current["rows"][0][:2], ["SKU0000", 99000])
                self.assertEqual(history["rows"][0][:2], ["SKU0000", 99000])
                self.assertEqual(cycle["carts"]["SKU0000"][1]["total"], 99000)
                self.assertEqual(current | {"rows": history["rows"]}, history)
                if name == "return":
                    self.assertEqual(current["rows"][0][-1], [])
                    self.assertEqual(
                        history["rows"][0][-1],
                        [[99000, 101999, row["steps"][-1]["edit"][1]["at"]]],
                    )
                else:
                    self.assertEqual(current, history)

    def test_offline_departure_and_revocation(self):
        for method in ("current", "history"):
            for name in ("early", "late", "revoked"):
                cycle = self.rows[name]["rounds"][0]
                first, retry = cycle["first"][method], cycle["retry"][method]
                self.assertEqual(
                    first["submit"][1], {"status": "unavailable", "route": None}
                )
                self.assertEqual(first["before"][1], first["after"][1])
                self.assertIsNotNone(first["after"][1]["pending"])
                outcome = {
                    "early": "accepted",
                    "late": "expired",
                    "revoked": "unavailable",
                }[name]
                self.assertEqual(retry["submit"][1]["status"], outcome)
                if name == "late":
                    quote = cycle["late_carts"]["SKU0000"][1]
                    self.assertGreater(quote["at"], cycle["at"] + 5000)
                    self.assertLess(retry["submit"][0] - quote["at"], 1600)
                if name == "revoked":
                    self.assertEqual(
                        retry["inputs"]["backup"], {"online": True, "authorized": False}
                    )
            withdrawn = self.rows["withdraw"]["rounds"][0]["first"][method]
            self.assertEqual(
                withdrawn["submit"][1], {"status": "withdrawn", "route": None}
            )
            self.assertEqual(withdrawn["checks"], [])

    def test_ambiguous_receipt_switch_does_not_duplicate(self):
        original, renew = self.rows["ambiguous"]["rounds"]
        for method in ("current", "history"):
            first = original["first"][method]
            self.assertEqual(
                first["submit"][1], {"status": "uncertain", "route": "primary"}
            )
            self.assertIs(first["notify"][0]["ack"], False)
            claim = first["after"][1]["claimed"]
            self.assertEqual(claim, first["notify"][0]["origin"])
            self.assertNotEqual(
                original["packets"][method]["pin"], renew["packets"][method]["pin"]
            )
            for follow in (original["retry"][method], renew["renew"][method]):
                self.assertEqual(
                    follow["inputs"]["backup"], {"online": True, "authorized": True}
                )
                self.assertEqual(
                    follow["submit"][1], {"status": "empty", "route": None}
                )
                self.assertEqual(follow["after"][1]["outcome"], "uncertain")
                self.assertEqual(follow["after"][1]["claimed"], claim)
                self.assertEqual(follow["notify"], [])

    def test_receipts_costs_and_primary_only_counterfactual(self):
        self.assertEqual(len(self.rows), 9)
        self.assertEqual(self.result["carts"], 90)
        self.assertEqual(self.result["panels"], 9)
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        for method, n in (("current", 4), ("history", 5)):
            v = self.result["methods"][method]
            self.assertEqual((v["frames"], v["unknown"]), (9282, 0))
            self.assertEqual(v["bytes"], 3720 if method == "current" else 3776)
            self.assertEqual((v["eligible"], v["attempts"], v["timely"]), (7, n, n))
            self.assertEqual((v["accepted"], v["uncertain"]), (n - 1, 1))
            self.assertEqual((v["primary"], v["backup"]), (2, n - 2))
            self.assertEqual(v["primary_only_possible"], n - 2)
            self.assertEqual((v["packets"], v["checks"]), (12, 21))
            self.assertEqual(
                v["bytes"],
                sum(
                    len(c["packets"][method]["raw"].encode())
                    for r in self.rows.values()
                    for c in r["rounds"]
                ),
            )
        stages = self.result["cases"]["return"]["stages"]
        self.assertFalse(stages["first"]["history"]["primary_possible"])
        self.assertTrue(stages["retry"]["history"]["primary_possible"])

    def test_independent_card_timing_limits(self):
        visible = [
            panel
            for case in self.result["cases"].values()
            for panel in case["screens"].values()
            if panel["ms"]
        ]
        self.assertEqual(len(visible), 9)
        self.assertEqual(self.result["gap_ms"], 37)
        self.assertEqual(min(p["cleared_before_ms"] for p in visible), 1044)
        for metric, bounds in (("ms", (3474, 3492)), ("first_ms", (326, 444))):
            times = [p[metric] for p in visible]
            self.assertEqual((min(times), max(times)), bounds)

    def test_reject_false_route_claim_or_receipt(self):
        cycle = self.rows["online"]["rounds"][0]
        first = cycle["first"]["history"]
        for obj, key, value in (
            (self.doc["after"], "orders", 1),
            (cycle["packets"]["history"], "pin", "0" * 64),
            (cycle["carts"]["SKU0000"][1], "fee", 0),
            (first["inputs"]["primary"], "online", False),
            (first["submit"][1], "route", "backup"),
            (first, "checks", first["checks"][:2]),
            (first["notify"][0], "cutoff", 0),
            (first["after"][1], "claimed", 0),
            (cycle["retry"]["history"], "notify", first["notify"]),
        ):
            with (
                self.subTest(key=key),
                patch.dict(obj, {key: value}),
                self.assertRaises(ValueError),
            ):
                shop.grade(self.doc)
        screens = self.rows["online"]["screens"]
        with (
            patch.dict(
                screens["history_backup"],
                {"samples": screens["history_primary"]["samples"]},
            ),
            self.assertRaises(ValueError),
        ):
            shop.grade(self.doc)
