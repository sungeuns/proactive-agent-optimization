import json
import unittest

from optional import catch_renew_markup as lab


class WooProductMarkup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.read()
        cls.shops = lab.restore(cls.data)
        cls.summary = cls.data["summary"]

    def test_round_trip_observations(self):
        self.assertEqual(lab.sha(lab.encode(self.shops)), lab.RAW_PIN)
        self.assertEqual(len(self.shops), 3)
        self.assertEqual(
            sum(len(read["body"]) for s in self.shops for _, _, read in s["steps"]), 216
        )
        for s in self.shops:
            self.assertFalse(
                any(read["orders"] or write["orders"] for _, write, read in s["steps"])
            )

    def test_real_clock_fields(self):
        for shop in self.shops:
            v = shop["versions"]["timezone"]
            detail = self.summary["by_zone"][v]
            self.assertEqual(len(detail["dates"]), 1)
            self.assertEqual(len(detail["ends"]), 2)
            early, late = map(lab.clock, detail["ends"])
            self.assertEqual(late - early, 300)
            for i in (2, 4):
                for _, state, base, _ in shop["steps"][i][2]["body"]:
                    h = lab.Price(base[0])
                    o = json.loads(base[1])
                    self.assertEqual(h.values, [120000, 95000])
                    self.assertIsNone(h.deadline)
                    self.assertEqual(lab.clock(o["validThrough"]), state[6])
                    self.assertEqual(
                        o["priceSpecification"][0]["validThrough"], o["priceValidUntil"]
                    )
                    with self.assertRaises(ValueError):
                        lab.clock(o["priceValidUntil"])

    def test_identity_is_not_recurrence(self):
        for r in self.summary["by_zone"].values():
            self.assertEqual(r["same_html_offer"], [8, 8])
            self.assertEqual(
                r["truth_changed"], ["WX-101", "WX-102", "WX-106", "WX-107"]
            )
        self.assertEqual(
            self.summary["same_dates"]["scores"]["changed_start"], [0, 0, 15]
        )
        self.assertEqual(
            self.summary["primary"]["scores"]["changed_start"], [30, 18, 0]
        )
        self.assertEqual(self.summary["primary"]["scores"]["lower"], [0, 0, 30])

    def test_history_or_timed_revisit(self):
        for mode in ("marked_html", "marked_offer", "posthoc_intermediate_offer"):
            for k, n in (("primary", 30), ("same_dates", 15), ("controls", 0)):
                self.assertEqual(self.summary[k]["scores"][mode], [n, 0, 0])
        for r in self.summary["by_zone"].values():
            self.assertEqual(
                r["controls"]["selected"]["intermediate"],
                ["WX-102", "WX-103", "WX-104"],
            )
        b = self.summary["primary"]["bytes"]
        self.assertEqual(b["offer"] + b["intermediate_offer"], 61188)
        self.assertEqual(b["marked_offer"], 36324)

    def test_tampering_wrong_day_or_unapproved_output(self):
        for stage in ("clock", "observation", "html", "stock"):
            s = lab.restore(self.data)[0]
            row = s["steps"][2][2]["body"][2]
            base, new = row[2:]
            if stage == "clock":
                o = json.loads(base[1])
                o["validThrough"] = o["priceValidUntil"]
                base[1] = json.dumps(o)
            if stage == "observation":
                o = json.loads(new[1])
                o[lab.HISTORY] = "1/120000"
                new[1] = json.dumps(o)
            if stage == "html":
                base[0] = base[0].replace("95,000", "99,000")
            if stage == "stock":
                row[1][4] = False
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                lab.audit_shop(s, "Asia/Seoul")

    def test_strict_boundaries(self):
        self.assertTrue(lab.eligible([3000, 120000], 95000, 6, 2999, 5999))
        self.assertFalse(lab.eligible([3000, 120000], 95000, 6, 3000, 5999))
        self.assertFalse(lab.eligible([3000, 120000], 95000, 6, 2999, 6000))
        self.assertFalse(lab.eligible([3000, 95000], 95000, 6, 2999, 5999))
        self.assertFalse(lab.eligible([3000, 120000], 95000, None, 2999, 5999))
