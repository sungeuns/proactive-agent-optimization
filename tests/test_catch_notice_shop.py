"""Verify timing evidence against the actual encoded guest responses, offline."""

import copy
import json
import unittest

from optional import catch_notice_overhead as overhead
from optional import catch_notice_shop as lab


class NoticeShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.FILE.read_bytes())

    def test_all_measurements(self):
        summary = lab.verify(self.doc)
        self.assertEqual(list(summary["medians"]), [1, 5, 10, 25, 50, 100])
        self.assertEqual(summary["peer_keys"], ["ow_public_example"])
        self.assertEqual(len(self.doc["rows"]), 54)
        self.assertEqual(sum(len(r["calls"]) for r in self.doc["rows"]), 609)
        self.assertEqual(self.doc["before"]["orders"], 0)

    def test_callback_count_positive_control(self):
        doc = json.loads(overhead.FILE.read_bytes())
        summary = overhead.verify(doc)
        for n in (1, 100):
            self.assertEqual(summary[n]["A"]["bytes"], summary[n]["B"]["bytes"])
            self.assertEqual(summary[n]["D"]["calls"], n)
        for event in doc["rows"]:
            if event["mode"] in ("C", "D"):
                self.assertEqual(event["row"]["calls"], event["n"])
        row = next(r["row"] for r in doc["rows"] if r["mode"] == "D")
        row["calls"] = 0
        with self.assertRaises(ValueError):
            overhead.verify(doc)

    def test_independent_compression(self):
        first = self.doc["rows"][0]["calls"][0]
        self.assertEqual(len(lab.body(self.doc, first)), first["bytes"])
        for field in ("bytes", "gzip"):
            with self.assertRaises(ValueError):
                lab.body(self.doc, first | {field: first[field] + 1})

    def test_per_sku_timestamps(self):
        items = json.loads(lab.sample(100))
        self.assertEqual(
            len({x["extensions"]["offerwatch_notice"]["end"] for x in items}), 100
        )
        self.assertEqual(len({x["prices"]["price"] for x in items}), 100)
        for case in ("start", "end"):
            changed = copy.deepcopy(items)
            changed[0]["extensions"]["offerwatch_notice"][case] += 1
            with self.assertRaises(ValueError):
                lab.check_list(
                    json.dumps(changed).encode(), lab.SKUS, self.doc["seed"], "C"
                )

    def test_missing_or_changed_offer(self):
        items = json.loads(lab.sample())
        for key in ("price", "sale_price"):
            changed = copy.deepcopy(items)
            changed[0]["prices"][key] = "1"
            with self.assertRaises(ValueError):
                lab.check_list(
                    json.dumps(changed).encode(), lab.SKUS[:5], self.doc["seed"], "C"
                )
        with self.assertRaises(ValueError):
            lab.check_list(
                json.dumps(items[:-1]).encode(), lab.SKUS[:5], self.doc["seed"], "C"
            )

    def test_item_identity_and_sale(self):
        raw = lab.body(self.doc, self.doc["rows"][0]["calls"][0])
        for sku, base in (
            (lab.SKUS[1], self.doc["seed"]["base"]),
            (lab.SKUS[0], self.doc["seed"]["base"] + 1),
        ):
            with self.assertRaises(ValueError):
                lab.check_item(raw, sku, base)

    def test_negative_cases(self):
        self.assertEqual(
            self.doc["refused"], {"none": False, "id": False, "duplicate": False}
        )
        probes = self.doc["probes"]
        for op in ("cookie", "auth"):
            (item,) = json.loads(lab.body(self.doc, probes[op]))
            self.assertFalse(item["extensions"]["offerwatch_notice"])
        products = json.loads(lab.body(self.doc, probes["notice"]))
        times = {x["sku"]: x["extensions"]["offerwatch_notice"] for x in products}
        self.assertNotIn("WX-109", times)
        self.assertNotIn("WX-111", times)
        self.assertEqual(sorted(s for s, v in times.items() if v), ["WX-101", "WX-107"])
        self.assertEqual(times["WX-107"]["end"], self.doc["changed"]["at"] + 120)

    def test_duration_and_approval_tampering(self):
        for field in ("elapsed_us", "host_us", "cpu_us"):
            doc = copy.deepcopy(self.doc)
            doc["rows"][0]["calls"][0][field] = 0
            with self.assertRaises(ValueError):
                lab.verify(doc)
        doc = copy.deepcopy(self.doc)
        doc["refused"]["none"] = True
        with self.assertRaises(ValueError):
            lab.check_probes(doc)


if __name__ == "__main__":
    unittest.main()
