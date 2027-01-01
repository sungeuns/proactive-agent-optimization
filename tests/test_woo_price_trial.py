"""Regrade the recorded virtual screens independently of the live lab."""

import hashlib
import json
import unittest

from optional.woo.price_trial import ARMS, KEYS, READERS, REPORT, TICKS
from optional.woo.screen import inspect
from tools.pack_woo import price_package


class PriceScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.trials = cls.data["trials"]

    def test_checkout_reference_and_order_of_events(self):
        self.assertEqual(
            self.data["plugin_sha256"], hashlib.sha256(price_package()).hexdigest()
        )
        self.assertEqual(self.data["arms"], dict(zip(KEYS, ARMS, strict=True)))
        self.assertEqual(
            [t["case"] for t in self.trials], ["prompt", "delayed", "shipping"]
        )
        for t in self.trials:
            zero = t["origin"] * 1000
            begin, end = ((t[x] - t["origin"]) * 1000 for x in ("first", "end"))
            self.assertIn(begin, (6000, 7000))
            self.assertEqual(end - begin, 14000)
            self.assertTrue(
                t["initial"][1]
                <= t["enrolled"]
                <= t["ready"]
                <= t["selected"]
                <= t["saved"]
                < zero
            )
            self.assertEqual(t["initial"][2:], [140000, 0, 10000])
            self.assertEqual(t["orders"], 0)
            start_job, end_job = t["actions"]
            due = end if t["case"] == "delayed" else begin
            self.assertTrue(
                zero + due + 2000
                <= start_job[1]
                <= start_job[2]
                <= end_job[1]
                <= end_job[2]
            )
            self.assertGreaterEqual(end_job[1], zero + end + 4000)
            for key in ("before", "live", "late", "after"):
                quote = t["audit"][key]
                live = key in ("live", "late")
                self.assertTrue(quote["from"] <= quote["to"])
                if live:
                    self.assertTrue(begin <= quote["from"] <= quote["to"] < end)
                elif key == "before":
                    self.assertLess(quote["to"], begin)
                else:
                    self.assertGreaterEqual(quote["from"], end)
                fee = live and t["case"] == "shipping"
                self.assertEqual(
                    quote["total"], (104999 if fee else 90000) if live else 140000
                )
                self.assertEqual(quote["shipping"], 15000 if fee else 0)
                self.assertEqual(quote["discount"], 10000)

    def test_reader_outputs_and_authorized_carts(self):
        for t in self.trials:
            saved = set()
            ceiling = 100000
            for offset, row in zip(TICKS, t["rows"], strict=True):
                self.assertEqual(row["rows"], 100)
                self.assertTrue(
                    (t["origin"] + offset) * 1000
                    <= row["from"]
                    <= row["built"]
                    <= row["to"]
                    < row["until"] * 1000
                )
                self.assertLessEqual(row["observed"] * 1000, row["built"])
                self.assertEqual(row["until"] - row["observed"], 30)
                self.assertEqual(row["version"], "2026.12.12")
                self.assertEqual(set(row["readers"]), set(READERS))
                active = offset in (11, 16)
                current = (
                    (99999 if t["case"] == "shipping" else 100000) if active else 150000
                )
                self.assertEqual(row["target"][1:], ["UTC", current, 1])
                for k, arm in self.data["arms"].items():
                    value = row["prices"][k]
                    cut = arm in ("native4096", "prices4096")
                    self.assertEqual(value, None if cut else current)
                    if arm in READERS:
                        evidence = row["readers"][arm]
                        self.assertEqual(evidence["requests"], 1)
                        self.assertIs(evidence["truncated"], cut)
                        self.assertLessEqual(
                            evidence["length"], 20000 if arm.endswith("20000") else 4096
                        )
                    wanted = active and not cut and k not in saved
                    self.assertEqual(k in row["carts"], wanted)
                    if not wanted:
                        self.assertNotIn(k, row["receipts"])
                        continue
                    start, finish, amount, shipping, discount = row["carts"][k]
                    self.assertTrue(row["to"] <= start <= finish < t["end"] * 1000)
                    self.assertEqual(amount, t["audit"]["live"]["total"])
                    self.assertEqual(amount, current + shipping - discount)
                    self.assertEqual(k in row["receipts"], amount <= ceiling)
                    if amount <= ceiling:
                        receipt = row["receipts"][k]
                        self.assertEqual(
                            (receipt["sku"], receipt["total"]), ("UTC", amount)
                        )
                        self.assertTrue(
                            finish // 1000 <= receipt["received"] < t["end"]
                        )
                        saved.add(k)

    def test_reconstruct_all_24_screen_traces(self):
        for t in self.trials:
            start = (t["first"] - t["origin"]) * 1000
            end = start + 14000
            eligible = t["audit"]["live"]["total"] <= 100000
            self.assertEqual(set(t["screens"]), set(KEYS))
            for k, screen in t["screens"].items():
                actual = inspect(
                    screen["samples"], start=start, end=end, eligible=eligible
                )
                self.assertEqual(actual, screen["score"])
                self.assertTrue(actual["coverage"])
                self.assertEqual(actual["flags"], [])
                expected = ("miss" if k in "ef" else "hit") if eligible else "quiet"
                self.assertEqual(actual["outcome"], expected)
                if expected == "hit":
                    (episode,) = actual["brackets"]
                    self.assertTrue(
                        start <= screen["requested_ms"] <= episode["by"] < end
                    )
                else:
                    self.assertIsNone(screen["requested_ms"])
