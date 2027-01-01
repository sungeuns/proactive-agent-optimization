"""Rescore frozen OfferCheck browser readings, with explicit counterexamples."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_offercheck_display as display


def counts(due, hit, false=0, late=0):
    return {"due": due, "hit": hit, "false": false, "miss": due - hit, "late": late}


def records(initial=False):
    path = display.RECORD
    if not initial:
        path = path.with_name("catch-renew-offercheck-display-checked.json")
    return json.loads(path.read_bytes())["runs"]


class OfferCheckDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = display.shop.frozen()["shops"][0]["rows"]

    def test_frozen_summaries_across_stores_and_delays(self):
        for initial in (True, False):
            reports = display.check(initial)
            self.assertEqual(len(reports), 4)
            for ((first, whole), worst), run in zip(
                reports, records(initial), strict=True
            ):
                self.assertEqual(worst, max(m["sample"] for m in run["log"]))
                self.assertLessEqual(worst, 390)
                self.assertEqual(
                    first,
                    {
                        "unit": counts(4, 1),
                        "words": counts(4, 4),
                        "copy": counts(4, 1 if initial else 4),
                        "shared": counts(4, 4),
                        "precise": counts(4, 4),
                        "confirm": counts(4, 4),
                    },
                )
                self.assertEqual(
                    whole,
                    {
                        "unit": counts(7, 1),
                        "words": counts(7, 5, 1),
                        "copy": counts(7, 1) if initial else counts(7, 5, 1),
                        "shared": counts(7, 7),
                        "precise": counts(7, 7),
                        "confirm": counts(7, 5),
                    },
                )
                for m in run["log"]:
                    self.assertEqual(m["after"], {})
                    self.assertGreater(m["post"], 450)
                    if m["seen"]:
                        self.assertLess(m["at"], 350)

    def test_digest_check_refuses_swapped_captures(self):
        with (
            patch.object(display, "PIN", display.CHECKED_PIN),
            self.assertRaises(ValueError),
        ):
            display.check(True)
        with (
            patch.object(display, "CHECKED_PIN", display.PIN),
            self.assertRaises(ValueError),
        ):
            display.check()

    def test_quantity_digit_must_not_enter_amount(self):
        bad = records(True)[0]["log"]
        good = records()[0]["log"]
        self.assertEqual(self.rows[1]["text"], "2개 합계 180,000원")
        self.assertEqual(bad[1]["totals"]["copy"], 2277000)
        self.assertEqual(good[1]["totals"]["copy"], 277000)
        self.assertNotIn("copy", bad[1]["attempted"])
        self.assertEqual(good[1]["seen"]["copy"], 277000)
        for initial, wrong in ((True, good), (False, bad)):
            with self.assertRaises(ValueError):
                display.score(self.rows, wrong, initial)
        self.assertEqual(display.amounts(self.rows[4])["copy"], 277001)
        for text in ("2개 180,000원", "3개 합계 180,000원", "2개 합계 180,000원 1개"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                display.amounts(self.rows[1] | {"text": text})

    def test_deadline_uses_visible_sample_not_attempt(self):
        log = records()[0]["log"][:2]
        for sample, expected in (
            (389.999, counts(1, 1)),
            (390, counts(1, 1)),
            (390.001, counts(1, 0, late=1)),
        ):
            log[1]["sample"] = sample
            result = display.score(self.rows[:2], log)
            self.assertEqual(result["precise"], expected)
        log[1]["seen"] = {}
        self.assertEqual(display.score(self.rows[:2], log)["precise"], counts(1, 0))

    def test_opposite_order_and_exact_amount_define_truth(self):
        # A valid crossing with a wrong visible amount counts as both false and missed.
        rows = deepcopy(self.rows[:2])
        log = records()[0]["log"][:2]
        rows[1]["carts"][1]["total"] = 277001
        self.assertEqual(display.score(rows, log)["shared"], counts(1, 0, 1))
        rows[1]["carts"][1]["total"] = 277002
        self.assertEqual(display.score(rows, log)["shared"], counts(0, 0, 1))
        self.assertEqual(
            display.score(rows[1:], [log[1] | {"attempted": {}, "seen": {}}])["shared"],
            counts(0, 0),
        )

    def test_confirmation_suppresses_false_entry_but_misses_returns(self):
        log = records()[0]["log"]
        self.assertEqual(log[10]["seen"], {"words": 277001, "copy": 277001})
        self.assertEqual(log[10]["totals"]["shared"], 277002)
        for index in (11, 13):
            self.assertEqual(log[index]["seen"], {"precise": 277001, "shared": 277001})
        self.assertEqual(
            display.score(self.rows[9:15], log[9:15])["confirm"], counts(2, 0)
        )

    def test_bad_measurements_and_residual_visibility(self):
        log = records()[0]["log"][:2]
        row = log[1]
        for field, value in (
            ("at", -1),
            ("at", row["sample"] + 1),
            ("post", row["sample"] - 1),
            ("foreground", "hidden"),
            ("after", {"shared": 277000}),
            ("totals", row["totals"] | {"shared": 277001}),
            ("attempted", {}),
            ("seen", {"unit": 277000}),
            ("seen", {"precise": 277001}),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                display.score(self.rows[:2], [log[0], row | {field: value}])
        with self.assertRaises(ValueError):
            display.score(self.rows[:1], log)
        with self.assertRaises(ValueError):
            display.score(self.rows[:2], log[:1])
