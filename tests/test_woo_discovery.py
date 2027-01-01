"""Recompute lifecycle, timing and screen claims on archived sensor readings."""

import json
import unittest

from optional.woo.blind import CASES, OUTPUT
from optional.woo.buyer import CADENCE, SECONDS
from optional.woo.probe import REPORT
from optional.woo.reader import MODES, POLLS, PUSH, candidate, hint, price_of
from optional.woo.screen import inspect


class Discovery(unittest.TestCase):
    def test_probe_independent_cart_and_store_index(self):
        r = json.loads(REPORT.read_bytes())
        self.assertEqual(r["before"], 140000)
        self.assertEqual(r["orders"], 0)
        first, last = r["jobs"]
        for name, lo, hi, live, index in (
            ("planned", -10, 0, False, False),
            ("live_before_job", 0, first, True, False),
            ("live_after_job", first, r["duration"], True, True),
            ("over_before_job", r["duration"], last, False, True),
            ("over_after_job", last, 100, False, False),
        ):
            sample = r["samples"][name]
            self.assertTrue(lo <= sample["begin"] <= sample["finish"] < hi)
            self.assertEqual(sample["guest"], 90000 if live else 140000)
            self.assertEqual(sample["storage"]["raw"], 100000 if index else 150000)
            self.assertEqual(sample["storage"]["view"], sample["guest"] + 10000)
            for mode in POLLS:
                if mode in sample["lists"]:
                    data = sample["lists"][mode]
                    self.assertEqual(hint(mode, data), sample["observed"][mode])
                    self.assertIn("DEAL", [r["sku"] for r in data])
                    self.assertEqual(
                        any(r["sku"] == "BASE" for r in data), mode != "filter"
                    )
                self.assertEqual(
                    candidate(sample["observed"][mode]),
                    index if mode in ("filter", "max") else live,
                )

    def test_hints_are_untrusted_and_price_is_conditional(self):
        self.assertTrue(candidate(110000))
        self.assertFalse(candidate(110001))
        self.assertFalse(candidate("100000"))
        self.assertFalse(candidate(None))
        self.assertFalse(hint("timer", ["OTHER"]))
        self.assertFalse(hint("action", []))
        self.assertFalse(hint("timer", ["UTC", "UTC"]))
        self.assertFalse(hint("flag", [{"sku": "UTC", "on_sale": False}]))
        with self.assertRaises(ValueError):
            hint("filter", [{"sku": "UTC"}] * 2)
        doc = "<del><bdi>150,000₩</bdi></del><ins><bdi>100,000&#8361;</bdi></ins>"
        self.assertEqual(hint("html", {"document": doc}), 100000)
        bad = {
            "sku": "UTC",
            "offers": [{"@type": "Offer", "priceCurrency": "KRW", "price": "50000"}],
        }
        with self.assertRaises(ValueError):
            hint(
                "markup",
                {
                    "document": doc
                    + '<script type="application/ld+json">'
                    + json.dumps(bad)
                    + "</script>"
                },
            )
        cart = {
            "status": "ready",
            "sku": "UTC",
            "total": 90000,
            "discount": 10000,
            "coupon_applied": True,
            "decimals": 0,
            "count": 1,
            "currency": "KRW",
        }
        self.assertEqual(price_of(cart), 90000)
        for field in cart:
            self.assertIsNone(price_of(cart | {field: None}))

    def test_blind_study_each_independent_screen_and_decision(self):
        studies = json.loads(OUTPUT.read_bytes())
        self.assertEqual(set(studies), set(CASES))
        for case, r in studies.items():
            self.assertEqual(r["orders"], 0)
            self.assertEqual(set(r["screens"]), set(MODES))
            self.assertEqual(set(r["trails"]), set(MODES))
            self.assertEqual((r["cadence"], r["budget"]), (CADENCE, SECONDS))
            self.assertLessEqual(r["enrolled"], r["selected"])
            self.assertLess(r["selected"], 0)
            start, end = r["start"], r["end"]
            self.assertTrue(9000 <= start <= 13000)
            self.assertEqual(end - start, 14000)
            self.assertTrue(start <= r["jobs"]["timer"] < end)
            self.assertEqual(r["jobs"]["action"] >= end, case == "delayed")
            self.assertGreater(r["jobs"]["closed"], end)
            eligible = case != "shipping"
            for label, q in r["audit"].items():
                live = label in ("live", "late")
                self.assertEqual(
                    q["total"], (90000 if eligible else 104999) if live else 140000
                )
                self.assertEqual(q["discount"], 10000)
                self.assertEqual(q["shipping"], 15000 if live and not eligible else 0)
                self.assertTrue(q["from"] <= q["to"])
                if live:
                    self.assertTrue(start <= q["from"] <= q["to"] < end)
                elif label == "before":
                    self.assertLess(q["to"], start)
                else:
                    self.assertGreaterEqual(q["from"], end)
            for mode, trace in r["trails"].items():
                with self.subTest(case=case, mode=mode):
                    self.assertLess(trace["ready"], 0)
                    if mode in PUSH:
                        self.assertEqual(len(trace["reads"]), 1)
                        self.assertGreaterEqual(trace["reads"][0][1], r["jobs"][mode])
                    else:
                        for i, (a, b, _) in enumerate(trace["reads"]):
                            self.assertTrue(
                                (i * CADENCE + 1) * 1000
                                <= a
                                <= b
                                < (i * CADENCE + 1 + CADENCE) * 1000
                            )
                        if trace["receipt"] is None:
                            self.assertEqual(
                                len(trace["reads"]), len(range(1, SECONDS, CADENCE))
                            )
                    causes = [t for _, t, value in trace["reads"] if candidate(value)]
                    self.assertEqual(len(causes), len(trace["carts"]))
                    for t, (began, finished, _) in zip(
                        causes, trace["carts"], strict=True
                    ):
                        self.assertTrue(t <= began <= finished)
                    successful = eligible and not (
                        case == "delayed" and mode in ("filter", "max", "action")
                    )
                    screen = r["screens"][mode]
                    score = inspect(
                        screen["samples"], start=start, end=end, eligible=eligible
                    )
                    self.assertEqual(score, screen["score"])
                    self.assertTrue(score["coverage"])
                    self.assertFalse(score["flags"])
                    self.assertEqual(score["confirmed"], successful)
                    if successful:
                        receipt = trace["receipt"]
                        self.assertEqual(receipt["total"], 90000)
                        self.assertEqual(trace["carts"][-1][2], receipt["total"])
                        self.assertTrue(
                            start
                            <= trace["carts"][-1][0]
                            <= trace["carts"][-1][1]
                            <= receipt["ms"]
                        )
                        self.assertTrue(
                            receipt["ms"]
                            <= screen["requested_ms"]
                            <= score["brackets"][0]["by"]
                            < end
                        )
                    else:
                        self.assertIsNone(trace["receipt"])
                        self.assertIsNone(screen["requested_ms"])
                        self.assertEqual(
                            score["outcome"], "miss" if eligible else "quiet"
                        )
