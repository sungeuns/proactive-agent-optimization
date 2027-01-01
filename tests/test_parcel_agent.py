"""Recompute the isolated domestic-delivery trial without OpenClaw or WooCommerce."""

import json
import unittest
from copy import deepcopy
from itertools import product

from optional import parcel_agent as a


class ParcelAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads(a.REPORT.read_bytes())
        cls.trace = a.unpack(cls.result["capture"])
        cls.pages = a.corpus()
        cls.index = {
            (*cls.pages[r["id"]][:3], r["mode"], r["limit"]): r
            for r in cls.trace["out"]
        }

    def test_archive(self):
        a.verify(self.result)
        self.assertEqual(len(self.index), 1104)
        self.assertEqual(sum(x["gets"] for x in self.trace["out"]), 1104)
        self.assertEqual(sum(x["saved"] is not None for x in self.trace["out"]), 138)
        self.assertEqual(
            a.verify_archive(),
            [[99999, 15000, 114999], [100000, 0, 100000], [100001, 0, 100001]],
        )

    def test_pricing_boundaries(self):
        for name, postal in product(a.cases(), a.ZIPS):
            actual = a.quote(a.cases()[name][-1], postal)
            self.assertEqual(actual, a.truth(name, postal))
        standard = a.record()
        answers = [a.quote(standard, p) for p in a.ZIPS]
        self.assertEqual(
            [x["total"] for x in answers], [100000, 105000, 105000, 100000]
        )
        self.assertEqual([x["candidate"] for x in answers], [True, False, False, True])
        self.assertIsNone(a.quote(a.record(extra=None), "63999")["total"])
        self.assertTrue(a.quote(a.record(extra=None), "64000")["can_order"])
        self.assertEqual(a.quote(a.record(price=99999), "01234")["fee"], 15000)
        for code in ("", "1234", "012345", "6300아", "63000 "):
            self.assertIsNone(a.quote(standard, code))

    def test_clock_and_stock(self):
        for seconds in (0, 59, 60, 61):
            price = a.quote(a.record(end=a.moment(seconds)), "62999")
            waiver = a.quote(a.record(until=a.moment(seconds)), "62999")
            self.assertEqual(price["candidate"], seconds >= 60)
            self.assertEqual(waiver["candidate"], seconds >= 60)
            self.assertEqual(price["can_order"], seconds > 0)
            self.assertTrue(waiver["can_order"])
            self.assertEqual(waiver["fee"], 0 if seconds else 15000)
        self.assertEqual(
            a.quote(a.record(price=82000, until=a.moment(20)), "62999")["until"],
            a.moment(3600),
        )
        self.assertFalse(a.quote(a.record(order=False), "64000")["can_order"])

    def test_exact_grammar_and_delays(self):
        for name, (visible, data, _) in a.cases().items():
            for style in (a.WORDS, a.LABELS):
                t = " ".join(a.phrases(visible, style))
                self.assertEqual(a.parse(t), visible)
                self.assertIsNone(a.parse(t + t))
                self.assertIsNone(a.parse(t.replace("DESK-71", "DESK-710")))
            raw = a.Original(a.page(name, "short", "embedded")).agreed()
            self.assertEqual(raw, visible if visible == data else None)
        for name in ("sum_wrong", "versions"):
            self.assertIsNone(a.quote(a.cases()[name][0], "62999"))
        for bad in [
            dict(a.record(), sku="DESK-710"),
            dict(a.record(), currency="USD"),
            dict(a.record(), lo="64000"),
        ]:
            self.assertIsNone(a.quote(bad, "63500"))

    def test_hidden_script_and_partial_output(self):
        for name, mode, limit, layout in product(
            a.cases(), a.MODES, a.LIMITS, a.LAYOUTS
        ):
            arow = self.index[name, layout, "plain", mode, limit]
            brow = self.index[name, layout, "embedded", mode, limit]
            self.assertEqual(arow["text"], brow["text"])
            self.assertEqual(arow["saved"], brow["saved"])
            self.assertGreater(brow["bytes"], arow["bytes"])
            self.assertFalse("parcel-terms" in brow["text"])
            if layout == "separate":
                self.assertFalse(arow["truncated"])
                self.assertNotIn("우편번호", arow["text"])
                self.assertIn("우편번호", a.page(name, layout, "plain"))
            if layout == "long" and limit == 4096:
                self.assertTrue(arow["truncated"])
                self.assertEqual(
                    arow["saved"],
                    self.index[name, layout, "plain", mode, 20000]["text"],
                )
                self.assertIsNone(a.parse(arow["text"]))

    def test_policies_and_counterexamples(self):
        t = self.result["results"]
        for view in ("plain", "embedded", "labels", "brief", "json"):
            r = t[f"short/{view}/text/4096"]
            self.assertEqual(r["clean"]["exact"], 60)
            for strategy, expected in {
                "local": (0, 14, 8, 2),
                "missing": (8, 14, 8, 2),
                "candidate": (30, 14, 0, 2),
                "threshold": (48, 16, 0, 0),
                "all": (92, 16, 0, 0),
                "later": (30, 12, 0, 4),
            }.items():
                self.assertEqual(
                    tuple(
                        r[strategy][key]
                        for key in ("extra_get", "correct_picks", "wrong_pick", "miss")
                    ),
                    expected,
                )
        for ab in self.result["additional_pairs"].values():
            self.assertEqual(ab["threshold"]["miss"], 2)
            self.assertEqual(ab["all"]["miss"], 0)

    def test_mutations(self):
        for field, value in [
            ("gets", 2),
            ("truncated", True),
            ("bytes", 0),
            ("text", "무료"),
        ]:
            changed = deepcopy(self.trace)
            changed["out"][0][field] = value
            with self.assertRaises(ValueError):
                a.validate_capture(changed)
        changed = deepcopy(self.result)
        changed["results"]["short/plain/text/4096"]["all"]["extra_get"] = 0
        with self.assertRaises(ValueError):
            a.verify(changed)
