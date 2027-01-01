"""Verify the saved dry-run decisions, public read bindings and closed-loop display evidence."""

import base64
import json
import unittest
import zlib
from copy import deepcopy

from optional import catch_renew as run
from optional import catch_renew_equal as equal
from optional import catch_renew_review as review


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = run.pair()

    def test_displays(self):
        for doc, count in zip(self.docs, (6, 4), strict=True):
            report = doc["report"]
            self.assertEqual([report[k]["hits"] for k in run.MODES], [6, 4, 2, count])
            self.assertEqual([report[k]["extra"] for k in run.MODES], [2, 0, 2, 0])
            for row in report.values():
                self.assertEqual(row["hits"] + row["miss"], 6)
                self.assertLess(row["gap_ms"], 100)
                self.assertLess(row["first_ms"][1], 1000)
                self.assertGreaterEqual(row["dwell_ms"][0], 3000)

    def test_counterfactuals(self):
        for doc, n in zip(self.docs, (6, 4), strict=True):
            saved = equal.compare(doc)
            self.assertEqual(saved["visible_html"], doc["choices"]["regular"])
            self.assertEqual(saved["subsets"], 2**n)
            table = saved["cost"]["clients"]
            for k, row in table.items():
                self.assertLess(row["same_host"][0], row["shared"][0])
                self.assertEqual(row["shared"][0] < row["per_agent"][0], k > 1)

    def test_missed_observation_does_not_change_oracle(self):
        for n in run.SKUS:
            for name in ("cart_initial", "cart_middle", "bills", "oracle"):
                a, b = (next(v for v in d[name] if v["sku"] == n) for d in self.docs)
                self.assertEqual(
                    {k: v for k, v in a.items() if k not in ("start", "end")},
                    {k: v for k, v in b.items() if k not in ("start", "end")},
                )
        self.assertNotIn("middle", self.docs[1])

    def test_image_mapping_and_metadata(self):
        for group, k, v in (
            ("templates", "WX-102", {}),
            ("before", "orders", 1),
            ("reset", "WX-107", 0),
        ):
            doc = deepcopy(self.docs[0])
            doc[group][k] = v
            with self.assertRaises(ValueError):
                review.verify(doc)

    def test_forged_display(self):
        for key in ("wrong", "unknown", "runs"):
            doc = deepcopy(self.docs[0])
            frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"])))
            frames["WX-101"]["regular"][key] += 1
            doc["frames"] = base64.b64encode(
                zlib.compress(run.w.encode(frames).encode())
            ).decode()
            with self.assertRaises(ValueError):
                review.verify(doc)

    def test_freshness_and_cart_mismatches(self):
        for key in ("middle", "cart", "initial", "no_reset", "fare", "choice"):
            doc = deepcopy(self.docs[0])
            if key == "middle":
                doc["middle"]["end"] += 1010
            if key == "cart":
                doc["oracle"][0]["fee"] = 0
            if key == "initial":
                doc["initial"]["raw"] = doc["middle"]["raw"]
            if key == "no_reset":
                doc["cart_middle"][-1]["on_sale"] = True
            if key == "fare":
                doc["entries"]["WX-101"]["bill"]["total"] += 1
            if key == "choice":
                doc["choices"]["regular"].append("WX-105")
            with self.subTest(key=key), self.assertRaises(ValueError):
                review.verify(doc)

    def test_fixed_visible_format(self):
        name = "WX-101"
        ids = {name: 6}
        data = {name: {"id": 6, "unit": 120000, "from_ms": 2000, "to_ms": 2400}}
        raw = equal.markup(data)
        self.assertEqual(equal.parse(raw, ids), data)
        for bad in (
            raw + raw,
            raw.replace(b"2000 ", b"2001 ").replace(b"2400", b"5000"),
            raw.replace(b"120000", b"0120000"),
            raw.replace(b"101", b"201"),
            b"<i>" + raw,
            b"x" * 5000,
        ):
            with self.assertRaises(ValueError):
                equal.parse(bad, ids)

    def test_last_display_needs_a_new_witness(self):
        doc = self.docs[0]
        first = review.wire(doc)["first"][0]
        opts = run.settings(doc["t"])
        for v in opts["watches"].values():
            v["last_shown_ms"] = doc["initial"]["end"]
        selected = run.renew.select(first, now_ms=first.observed_ms, **opts)
        self.assertEqual(len(selected["check"]), 6)
        for v in opts["watches"].values():
            v["last_shown_ms"] = doc["middle"]["start"]
        selected = run.renew.select(first, now_ms=first.observed_ms, **opts)
        self.assertEqual(selected["check"], [])
