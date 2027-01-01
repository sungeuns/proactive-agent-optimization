"""Replay the controlled interruptions without merchant software or screen access."""

import json
import re
import unittest
from copy import deepcopy

from optional.woo import resume_trial as trial
from tools import resume_report


class PostInsert(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(trial.REPORT.read_bytes())

    def test_incomplete_frames_are_withheld(self):
        totals = trial.verify(self.data)
        self.assertEqual(sum(t["inserts"] for t in totals.values()), 120)
        self.assertEqual(sum(t["unknown"] for t in totals.values()), 3)
        for suffix in ("", "_data"):
            self.assertEqual(
                [totals[m + suffix]["primary"] for m in trial.METHODS], [12] * 4
            )
            self.assertEqual(
                totals["claim" + suffix],
                {
                    "success": 9,
                    "primary": 12,
                    "miss": 2,
                    "repeated": 0,
                    "wrong": 0,
                    "unknown": 1,
                    "requests": 10,
                    "inserts": 15,
                },
            )
            self.assertEqual(totals["once" + suffix]["success"], 4)
            self.assertEqual(totals["cached" + suffix]["wrong"], 1)
            self.assertEqual(totals["late" + suffix]["wrong"], 0)
            self.assertEqual(totals["late" + suffix]["repeated"], 2)
            self.assertEqual(totals["late" + suffix]["success"], 10)
        self.assertEqual(
            sum(
                s["score"]["counts"]["samples"]
                for row in self.data["rows"]
                for s in row["screens"].values()
            ),
            19944,
        )
        self.assertEqual(sum(row["case"] != "high" for row in self.data["rows"]), 15)

    def test_interruption_boundaries(self):
        for row in self.data["rows"]:
            first, second = [c["claim"] for c in row["calls"]]
            if row["case"] in ("unknown", "reserved"):
                self.assertEqual(first["gate"], "claimed")
                self.assertEqual(second["gate"], "uncertain")
                self.assertEqual("response" in first, row["case"] == "unknown")
                self.assertNotIn("recorded", first)
                self.assertNotIn("render", second)

    def test_tamper(self):
        for i, step, key, field, value in [
            (0, 0, "claim", "rc", 71),
            (0, 1, "claim", "inserted", True),
            (1, 0, "once", "gate", "prepared"),
            (3, 0, "late", "recorded", True),
            (3, 1, "claim", "gate", "claimed"),
            (4, 1, "cached", "render", 105000),
            (4, 1, "late", "gate", "prepared"),
            (5, 0, "claim", "response", 900),
            (6, 1, "claim", "receive", "repeat"),
            (7, 1, "claim", "gate", "claimed"),
            (11, 0, "once", "receive", "accepted"),
            (12, 0, "claim", "recorded", False),
        ]:
            with self.subTest(i=i, policy=key):
                data = deepcopy(self.data)
                data["rows"][i]["calls"][step][key][field] = value
                with self.assertRaises(RuntimeError):
                    trial.verify(data)
        data = deepcopy(self.data)
        r = data["rows"][1]
        r["screens"]["once"] = r["screens"]["claim"]
        with self.assertRaisesRegex(RuntimeError, "Unattributed"):
            trial.verify(data)
        data = deepcopy(self.data)
        data["rows"][8]["screens"]["claim"]["score"]["coverage"] = True
        with self.assertRaisesRegex(RuntimeError, "Changed grade"):
            trial.verify(data)

    def test_seller_must_agree(self):
        row = {
            "sku": "UTC",
            "html": "<bdi>100,000₩</bdi>",
            "type": "simple",
            "stock": True,
            "schema": {
                "sku": "UTC",
                "offers": [
                    {
                        "@type": "Offer",
                        "priceCurrency": "KRW",
                        "price": "100000",
                        "availability": "https://schema.org/InStock",
                    }
                ],
            },
        }
        stamp = 1900000000
        a, b = [trial.page([row], t, stamp) for t in (False, True)]
        self.assertEqual(a, re.sub("<script.*?</script>", "", b))
        self.assertEqual(trial.parse(a, False, 6), trial.parse(b, True, 6))
        self.assertEqual(trial.parse(b, True, 6)[1], stamp)
        for text in (
            b.replace("+00:00", "+01:00"),
            b.replace(" UTC", " KST"),
            b.replace("100,000", "101,000"),
            b.replace("행사 종료", "종료"),
            b.replace("<h2>UTC", "<h2>ABC"),
            b[:-10],
        ):
            with self.assertRaises((RuntimeError, ValueError)):
                trial.parse(text, True, 6)

    def test_pairs(self):
        analyses = resume_report.payload()["pairs"]
        self.assertEqual(len(analyses), 10)
        for pair in analyses[:4]:
            self.assertEqual(pair["pairs"]["A_only"] + pair["pairs"]["B_only"], 0)
        self.assertEqual(analyses[3]["bounds"], [-8.333, 8.333])
        self.assertEqual(analyses[4]["bounds"], [41.667, 50.0])
        with self.assertRaises(ValueError):
            resume_report.study(self.data, "once", "claim_data")
        self.assertEqual(resume_report.generate(), resume_report.OUTPUT.read_bytes())
