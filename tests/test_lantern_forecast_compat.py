"""Check the schedule controls against the rendered HTML and native observations."""

import json
import re
import unittest
from copy import deepcopy
from datetime import datetime

from optional import lantern_forecast_compat as trial


def instant(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


class Compatibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.load()

    def test_visible_text(self):
        for case in self.doc["cases"]:
            pages = trial.render(case)
            self.assertEqual(set(pages), set(trial.NAMES))
            visible = {
                re.sub("<[^>]*>", "", p.split("<body>")[1]) for p in pages.values()
            }
            self.assertEqual(len(visible), 1)
            [hint] = re.findall(
                r'<script type="application/json" id="schedule">(.*?)</script>',
                pages["hint"],
            )
            self.assertEqual(set(json.loads(hint)), {"sku", "start", "end"})
            self.assertEqual(
                re.findall(r'<time datetime="(.*?)">', pages["time"]),
                [json.loads(hint)[k] for k in ("start", "end")],
            )

    def test_independent_clock(self):
        self.assertEqual(len(self.doc["cases"]), 144)
        styles = set()
        for case, (moment, readings) in zip(
            self.doc["cases"], self.doc["observations"], strict=True
        ):
            pages = trial.render(case)
            for key in ("offer_sale", "offer_regular", "offer_current"):
                [block] = re.findall(
                    r'<script type="application/ld\+json">(.*?)</script>', pages[key]
                )
                offers = json.loads(block)["offers"]
                [active] = [
                    o
                    for o in offers
                    if instant(o["validFrom"]) <= moment < instant(o["validThrough"])
                ]
                styles.add((type(active["price"]), active["validFrom"].endswith("Z")))
                amount = str(active["price"])
                self.assertEqual(readings[key]["css"][:2], [amount, "KRW"])
                self.assertEqual(
                    readings[key]["css"][2], active["availability"].rsplit("/", 1)[1]
                )
                self.assertEqual(readings[key]["schema"][0], str(offers[0]["price"]))
                if key == "offer_current":
                    self.assertEqual(offers[0], active)
        self.assertEqual(styles, {(int, True), (str, True), (int, False), (str, False)})

    def test_template_results(self):
        results = self.doc["summary"]
        gold = results["schema"]["current"]
        self.assertEqual(gold["match"], 144)
        self.assertEqual(gold["correct"], 16)
        self.assertEqual(gold["clean_series"], 8)
        self.assertEqual(gold["early"] + gold["late"] + gold["blocked"], 0)
        for name in trial.NAMES:
            self.assertEqual(results["css"][name], gold)
        for name in ("time", "hint", "offer_current"):
            self.assertEqual(results["schema"][name], gold)
        for pair in ("offer", "graph", "scripts"):
            a = results["schema"][pair + "_sale"]
            b = results["schema"][pair + "_regular"]
            self.assertEqual((a["early"], a["late"], a["correct"]), (8, 8, 16))
            self.assertEqual((b["missed"], b["correct"]), (16, 0))
        self.assertEqual(results["schema"]["no_stock"]["blocked"], 32)
        self.assertEqual(results["schema"]["aggregate"]["blocked"], 32)

    def test_reject_bad_evidence(self):
        doc = deepcopy(self.doc)
        doc["observations"][0][1]["offer_sale"]["schema"][0] = "10000"
        with self.assertRaisesRegex(ValueError, "Unexpected observation"):
            trial.verify(doc)
        doc = deepcopy(self.doc)
        doc["summary"]["schema"]["offer_sale"]["early"] = 0
        with self.assertRaisesRegex(ValueError, "Score mismatch"):
            trial.verify(doc)

    def test_price_and_stock_boundaries(self):
        obs = self.doc["observations"]
        for case, (_, readings) in zip(self.doc["cases"], obs, strict=True):
            price, availability, _, _, tick = case
            expected = tick in (0, 59) and price != 9501 and availability == "InStock"
            result = trial.score(case, readings["time"]["schema"])
            self.assertEqual(result["correct"], expected)
            self.assertEqual(result["eligible"], expected)
