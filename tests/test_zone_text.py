"""Regrade actual text-mode trials from raw public pages, checkout and pixel evidence."""

import hashlib
import json
import unittest
from collections import Counter

from optional.woo import screen, zone_deadline, zone_text, zone_trial
from tools.woo_watch import Invalid
from tools.zone_brief import checked


class WebFetchStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads(zone_trial.TEXT_REPORT.read_bytes())
        cls.arms = data["arms"]
        cls.trials = data["trials"]

    def test_observed_shipping_changes_and_no_orders(self):
        self.assertEqual(self.arms, zone_text.LABELS)
        self.assertEqual([t["case"] for t in self.trials], list(zone_trial.TEXT_CASES))
        for t in self.trials:
            base = t["origin"] * 1000
            jp, kr, restore = t["writes"]
            self.assertTrue(
                t["initial"][1]
                <= t["enrolled"]
                <= t["ready"]
                <= t["selected"]
                < base
                < jp[0]
                <= jp[1]
                < t["begin"]
                <= kr[0]
                <= kr[1]
                < t["end"]
                <= restore[0]
                <= restore[1]
            )
            self.assertEqual(t["orders"], 0)
            self.assertEqual(t["initial"][2:], [140000, 0, 10000])
            amount = 99999 if t["case"] == "near_miss" else 100000
            for i, r in enumerate(t["rows"]):
                self.assertTrue(
                    base + 3000 * i
                    <= r["from"]
                    <= r["built"]
                    <= r["extracted"]
                    <= r["to"]
                    < base + 3000 * (i + 1)
                )
                self.assertEqual(r["data"]["price"], amount)
                self.assertEqual(r["data"]["zones"]["JP"]["before_coupon"], i >= 1)
                self.assertEqual(r["data"]["zones"]["KR"]["before_coupon"], i in (3, 4))
                fee = 0 if i in (3, 4) and amount == 100000 else 15000
                for quote in (r["oracle"], *r["carts"].values()):
                    self.assertEqual(quote[2:], [amount + fee - 10000, fee, 10000])
                    self.assertTrue(r["from"] <= quote[0] <= quote[1] <= r["to"])
                    if i in (3, 4):
                        self.assertTrue(kr[1] <= quote[0] <= quote[1] < t["end"])

    def test_raw_bodies_and_duplicate_extracts(self):
        count = 0
        for t in self.trials:
            case = t["case"]
            for i, r in enumerate(t["rows"]):
                stale = (case == "first_stale" and i == 3) or (
                    case == "all_stale" and i in (3, 4)
                )
                index = 2 if stale else i
                self.assertEqual(r["source"], index)
                source = t["rows"][index]["data"]
                bodies = zone_text.sources(
                    source, *zone_trial.layout(case, index * 3), case == "conflict"
                )
                evidence = r["reader"]
                self.assertEqual(
                    (evidence["max_chars"], evidence["openclaw"]), (4096, "2026.12.12")
                )
                extracts = []
                for html, call in zip(bodies, evidence["samples"], strict=True):
                    self.assertEqual(
                        call["sha256"], hashlib.sha256(html.encode()).hexdigest()
                    )
                    article = call["results"]["text"]
                    self.assertFalse(article["truncated"])
                    self.assertEqual(article["requests"], 1)
                    self.assertNotIn("before_coupon", article["text"])
                    extracts.append(article["text"])
                    count += 1
                self.assertEqual(extracts[0], extracts[1])
                if case == "conflict" and i in (3, 4):
                    with self.assertRaises(Invalid):
                        checked(extracts[2])
                else:
                    self.assertEqual(checked(extracts[2]), source)
        self.assertEqual(count, 126)

    def test_policy_replay_and_single_receipt(self):
        hits = Counter()
        carts = Counter()
        for t in self.trials:
            for key, method in zip("abcdefgh", zone_text.MODES, strict=True):
                last = None
                delivered = False
                spent = 0
                for i, r in enumerate(t["rows"]):
                    source = 2 if key in "fh" else int(key == "d")
                    text = r["reader"]["samples"][source]["results"]["text"]["text"]
                    wanted = (
                        None
                        if delivered
                        else zone_text.decide(text, method, last, spent)
                    )
                    self.assertEqual(wanted is not None, key in r["carts"])
                    self.assertEqual(set(r["issued"]), set(r["receipts"]))
                    if wanted is not None:
                        last = wanted
                        spent += 1
                        self.assertGreaterEqual(r["carts"][key][0], r["extracted"])
                    commit = wanted is not None and r["oracle"][2] <= 100000
                    self.assertEqual(commit, key in r["receipts"])
                    if commit:
                        self.assertFalse(delivered)
                        receipt = r["receipts"][key]
                        self.assertEqual(
                            [receipt["total"], receipt["sku"]], [90000, "UTC"]
                        )
                        when, timeout = r["issued"][key]
                        self.assertEqual(timeout, 750)
                        self.assertTrue(
                            r["carts"][key][1] // 1000
                            <= receipt["received"]
                            <= when // 1000
                        )
                        self.assertEqual(
                            when, t["origin"] * 1000 + t["screens"][key]["requested_ms"]
                        )
                        delivered = True
                self.assertLessEqual(spent, 6 if key == "g" else 2)
                carts[key] += spent
                s = t["screens"][key]
                score = screen.inspect(
                    s["samples"],
                    start=t["writes"][1][1] - t["origin"] * 1000,
                    end=14400,
                    eligible=t["case"] != "near_miss",
                )
                self.assertEqual(s["score"], score)
                self.assertTrue(score["coverage"])
                self.assertFalse(score["flags"])
                self.assertEqual(score["confirmed"], delivered)
                self.assertEqual(
                    score["outcome"],
                    "hit"
                    if delivered
                    else "quiet"
                    if t["case"] == "near_miss"
                    else "miss",
                )
                hits[key] += score["confirmed"]
        self.assertEqual(list(hits.values()), [0, 0, 1, 1, 5, 4, 6, 4])
        self.assertEqual(list(carts.values()), [7, 14, 14, 14, 13, 12, 30, 4])

    def test_separate_display_expiry_exercise(self):
        cases = json.loads(zone_deadline.REPORT.read_bytes())
        counts = Counter()
        self.assertEqual(len(cases), 4)
        for i, case in enumerate(cases):
            for j, key in enumerate("abcdefgh"):
                arm = case["arms"][key]
                expected = (1100, 650, 475, 50)[j // 2]
                self.assertEqual(arm["lead"], expected)
                self.assertLessEqual(abs(arm["actual"] - expected), 2)
                self.assertEqual(arm["bounded"], (i + j) % 2 == 1)
                remaining = arm["actual"]
                cap = zone_text.lifetime(2200 - remaining, 2200)
                self.assertEqual(arm["timeout"], cap if arm["bounded"] else 750)
                s = case["screens"][key]
                score = screen.inspect(s["samples"], start=0, end=2200, eligible=True)
                self.assertTrue(score["coverage"])
                self.assertEqual(score, s["score"])
                if arm["timeout"] is None:
                    self.assertIsNone(s["requested_ms"])
                    self.assertEqual(score["outcome"], "miss")
                elif not score["confirmed"]:
                    self.assertEqual(score["flags"], ["visible_at_or_after_end"])
                counts[arm["bounded"], score["confirmed"], arm["timeout"] is None] += 1
        self.assertEqual(
            counts,
            {
                (False, True, False): 4,
                (False, False, False): 12,
                (True, True, False): 8,
                (True, False, True): 8,
            },
        )
        self.assertEqual(zone_text.lifetime(0, 500), 350)
        self.assertIsNone(zone_text.lifetime(1, 500))
