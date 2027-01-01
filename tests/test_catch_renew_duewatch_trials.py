"""Check pilot accounting, interruption, packed source bytes and trace tampering."""

import base64
import io
import json
import re
import unittest
import zipfile

from optional import catch_renew_duewatch as lab
from optional import catch_renew_duewatch_kit as kit
from optional import catch_renew_duewatch_lease as refresh


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = lab.compute()
        cls.shop = lab.load("repeat")

    def test_archive_and_invariants(self):
        raw = lab.OUT.read_bytes()
        self.assertEqual(
            lab.digest(raw),
            "db249c7820567f8917e8894dd7e41f0a752cbcb1a91d798a10b266be552450fb",
        )
        lab.same(self.result, json.loads(raw), "recorded costs")
        self.assertEqual(sum(x["frames"] for x in self.result["records"]), 53784)
        for r in self.result["records"]:
            self.assertEqual(len(r["lanes"]), 12)
            for method in lab.METHODS:
                lanes = [x for x in r["lanes"] if x["method"] == method]
                self.assertEqual({x["format"] for x in lanes}, {"html", "json"})
                for item in lanes:
                    self.assertEqual(item["unknown"], 0)
                    self.assertEqual(item["valid"], item["issued"])
                    self.assertLess(item["maxGapMs"], 100)
                    self.assertEqual(
                        set(item["longestMs"]), set(item["msToWakeDecisionIssue"])
                    )

    def test_cost_at_equal_timeliness(self):
        t = self.result["totals"]
        self.assertEqual([t[m]["valid"] for m in lab.METHODS], [20, 20, 20, 4, 16, 20])
        self.assertEqual([t[m]["clean"] for m in lab.METHODS], [19, 20, 17, 4, 16, 20])
        self.assertEqual(
            [t[m]["receivedLate"] for m in lab.METHODS], [0, 0, 2, 0, 0, 0]
        )
        self.assertEqual([t[m]["shopLate"] for m in lab.METHODS], [1, 0, 2, 0, 0, 0])
        self.assertEqual(
            [t[m]["requests"] for m in lab.METHODS], [126, 24, 24, 4, 20, 24]
        )
        self.assertEqual(
            [t[m]["wireBytes"] for m in ("direct", "hybrid")], [82779, 14748]
        )
        self.assertEqual(
            [t[m]["reads"] for m in ("fast", "slow", "hybrid")], [1740, 220, 88]
        )

    def test_reject_corrupted_evidence(self):
        s = self.shop
        event = next(r for r in s["requests"] if r["lane"] == 0)
        for row, name, bad in [
            (s["lanes"][0]["stats"], "reads", 0),
            (s["changes"][2]["row"]["hint"], "reviewAt", 1),
            (s["changes"][4]["row"], "state", "active"),
            (s["changes"][0]["action"], "held", 1),
            (event["carts"][0]["cart"]["result"], "total", 99999),
            (event["read"], 2, []),
            (event, "heard", 1),
            (event["signal"], "items", [{"sku": "OW-G"}]),
            (event["carts"][0], "ok", False),
            (s["metrics"][0], 1, 0),
        ]:
            value = row[name]
            try:
                row[name] = bad
                with self.assertRaises(ValueError):
                    lab.audit(s, True)
            finally:
                row[name] = value

    def test_pixels(self):
        results = refresh.compute()
        for _, _, fixed, live in results[1:4]:
            self.assertGreaterEqual(live["beforeMs"], 500)
            self.assertGreaterEqual(fixed["beforeMs"], 500)
            self.assertGreater(fixed["lateFrames"], 0)
            self.assertEqual(live["lateFrames"], 0)
        for pos in (4, 5, 7):
            _, _, fixed, live = results[pos]
            self.assertGreater(fixed["overMs"], 500)
            self.assertEqual(live["lateFrames"], 0)
        for pos in (0, 6):
            self.assertGreater(results[pos][-1]["beforeMs"], 500)
        self.assertEqual(results[-1][-1]["beforeMs"], 0)

    def test_lease_receipt_tampering(self):
        data = json.loads(refresh.capture.OUT.read_bytes())
        data["trials"][2]["events"][1]["clear"][2] = 999
        with self.assertRaises(ValueError):
            refresh.audit(data)

    def test_embedded(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as outer:
            data = outer.read("실습.html")
            blob = re.search(rb'const kit =\s*"([^"]+)"', data)[1]
            with zipfile.ZipFile(
                io.BytesIO(base64.b64decode(blob, validate=True))
            ) as embedded:
                self.assertEqual(
                    {n: embedded.read(n) for n in embedded.namelist()}, kit.engine()
                )
                self.assertEqual(len(outer.namelist()), 12)
                self.assertEqual(
                    set(embedded.namelist()), set(outer.namelist()) - {"실습.html"}
                )
