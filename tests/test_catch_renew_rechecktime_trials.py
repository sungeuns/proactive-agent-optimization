"""Reconstruct paired rechecks from HTTP logs and timestamped display frames."""

import json
import unittest

from optional import catch_renew_rechecktime as lab


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = lab.compute()
        cls.shop = lab.load("first")

    def test_record(self):
        raw = lab.OUT.read_bytes()
        self.assertEqual(
            lab.digest(raw),
            "62da9e2740f32e6aad5bc5be73c0d8173a9ddd4db7c70299c92973ed46c6e30c",
        )
        lab.same(self.doc, json.loads(raw), "measured counts")
        self.assertEqual(sum(r["frames"] for r in self.doc["records"]), 62748)
        self.assertEqual(
            sum(r["http"]["cart"]["requests"] for r in self.doc["records"]), 62
        )
        self.assertEqual(
            sum(r["http"]["board"]["requests"] for r in self.doc["records"]), 108
        )

    def test_gains(self):
        self.assertEqual(
            {
                m: (v["valid"], v["items"], v["slots"])
                for m, v in self.doc["totals"].items()
            },
            {
                "second": (20, 888, 204),
                "five": (8, 186, 40),
                "last": (12, 28, 28),
                "signal": (4, 12, 12),
                "fine": (16, 28, 28),
                "coarse": (6, 14, 14),
                "both": (20, 32, 32),
            },
        )
        for r in self.doc["records"]:
            for mode in lab.d.METHODS:
                x, y = [v for v in r["lanes"] if v["method"] == mode]
                self.assertEqual(set(x["longestMs"]), set(y["longestMs"]))
                for lane in (x, y):
                    self.assertLess(lane["maxGapMs"], 100)
                    self.assertEqual(lane["valid"], lane["issued"])
                    self.assertEqual(lane["bad"] + lane["unknown"], 0)
                    self.assertTrue(all(n >= 500 for n in lane["longestMs"].values()))

    def test_latency(self):
        after = self.doc["posthoc"]
        self.assertEqual(max(a["hits"] for a in after["lead"]), 6)
        self.assertEqual(
            [r["hits"] for r in after["lag"] if r["clock"] == 0], [10, 10, 10, 8, 8, 8]
        )
        self.assertEqual(
            [r["hits"] for r in after["lag"] if r["signal"] == 0], [10, 10, 2, 2, 2, 2]
        )
        self.assertEqual(after["phases"]["periodic"][1]["worst"], 10)
        self.assertEqual(after["phases"]["periodic"][4]["best"], 6)
        self.assertEqual(after["phases"]["guard"][4]["sumHits"], 44)

    def test_bad_evidence(self):
        s = self.shop
        for record, key, bad in [
            (s["board"]["fine"]["OW-E"], "reviewAt", None),
            (s["ticks"][0]["shared"]["result"]["rows"]["OW-A"], 4, 0),
            (s["ticks"][11]["signal"], "held", 1),
            (s["ticks"][11]["carts"]["OW-E"]["result"], "total", 99999),
            (s["lanes"][0]["events"][0], "keys", ["OW-G"]),
            (s["lanes"][6]["events"][0]["decisions"][0], "ok", False),
            (s["holds"][2], "until", 0),
            (s["metrics"][0], 0, 3),
        ]:
            old = record[key]
            try:
                record[key] = bad
                with self.assertRaises(ValueError):
                    lab.audit(s, False)
            finally:
                record[key] = old

    def test_visible_does_not_follow_from_issue(self):
        s = self.shop
        copied = [list(row) for row in s["frames"]]
        positions = [i for i, row in enumerate(copied) if row[6][1] == "OW-E"]
        for i in positions[10:18]:
            copied[i][6] = [copied[i][6][0], "blank"]
        copied[1][6] = [copied[1][6][0], "OW-G"]
        copied[2][6] = [copied[2][6][0], "unknown"]
        lane = lab.audit({**s, "frames": copied}, False)["lanes"][6]
        self.assertEqual(
            [lane[k] for k in ["issued", "valid", "bad", "unknown"]], [5, 4, 1, 1]
        )
