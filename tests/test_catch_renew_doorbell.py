"""Exercise display continuity, controls, and the isolated cashier/worker record."""

import copy
import unittest

from optional import catch_renew_doorbell as lab


class ContinuousSamples(unittest.TestCase):
    def test_both_endpoints_required_before_expiry(self):
        r = lab.pixels([[x, "exact"] for x in range(799, 1800, 100)])
        self.assertTrue(r["timely"])
        self.assertEqual(r["longest"], 1000)
        r = lab.pixels([[x, "exact"] for x in range(800, 1801, 100)])
        self.assertFalse(r["timely"])
        self.assertEqual(r["longest"], 900)
        self.assertEqual(r["after"], 1)
        self.assertEqual(r["last_after_ms"], 0)

    def test_missing_sample_prevents_join(self):
        frames = [[x, "exact"] for x in range(0, 1100, 100)]
        frames[6][0] += 1
        result = lab.pixels(frames)
        self.assertFalse(result["timely"])
        self.assertEqual(result["segments"], 2)
        self.assertEqual(result["longest"], 500)
        frames[6][0] = frames[5][0]
        with self.assertRaises(ValueError):
            lab.pixels(frames)

    def test_wrong_price_blank_or_unknown_breaks_run(self):
        for middle in ("wrong", "unknown", "blank"):
            r = lab.pixels(
                [[x, middle if x == 500 else "exact"] for x in range(0, 1100, 100)]
            )
            self.assertEqual(r["longest"], 400)
            self.assertEqual(r["wrong"], int(middle == "wrong"))
            self.assertEqual(r["unknown"], int(middle == "unknown"))
            self.assertFalse(r["timely"])


class ClosedTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = lab.verified()

    def row(self, index):
        return copy.deepcopy(self.doc["samples"][index])

    def test_report(self):
        scores = lab.summary(self.doc)
        for name, stats in scores.items():
            self.assertEqual(stats["trials"], 21)
            self.assertEqual(stats["samples"], 2268)
            self.assertEqual(stats["calls"], 8)
            self.assertEqual(stats["requested"], 6)
            self.assertEqual(stats["timely"], 5)
            self.assertEqual(stats["wrong"], 0)
            self.assertEqual(stats["after"], 18)
            self.assertEqual(stats["bytes"], 12675 if name == "html" else 6593)
            for arm, expected in zip(lab.KINDS, [0, 1, 2], strict=True):
                main = stats["main"][arm]
                self.assertEqual(sum(v >= 1000 for v in main.values()), expected)
                self.assertEqual(
                    {main[k] for k in ("off", "stock", "steady", "late")}, {0}
                )
            follow = stats["follow"]
            self.assertEqual(follow["repeat"]["segments"], 1)
            self.assertFalse(follow["blocked"]["timely"])
            self.assertEqual(
                follow["crash"]["last_after_ms"], 340 if name == "html" else 341
            )
        self.assertEqual(scores["html"]["main"]["both"]["gap"], 1179)
        self.assertEqual(scores["json"]["main"]["both"]["gap"], 1180)

    def test_distinguishable_pixel_controls_and_title(self):
        d = copy.deepcopy(self.doc)
        d["images"]["wrong"] = d["images"]["exact"]
        with self.assertRaises(ValueError):
            lab.templates(d)
        d = copy.deepcopy(self.doc)
        d["cal"][2][2]["items"][0][0] = "Mug · 100,001원"
        with self.assertRaises(ValueError):
            lab.templates(d)
        d = copy.deepcopy(self.doc)
        d["cal"][0][1] = d["cal"][1][1]
        with self.assertRaises(ValueError):
            lab.templates(d)

    def test_wrong_or_partial_matrix(self):
        for missing in (False, True):
            d = copy.deepcopy(self.doc)
            if missing:
                d["samples"].pop()
            else:
                d["samples"][3]["html"] = True
            with self.assertRaises(ValueError):
                lab.audit(d)

    def test_coin_amount_and_freshness(self):
        for field, value in (
            ("total", 100001),
            ("sku", "Cup"),
            ("rev", 5),
            ("end", 0),
            ("checked", 2),
            ("quantity", True),
            ("currency", "EUR"),
        ):
            r = self.row(6)
            r["calls"][0]["reply"][field] = value
            with self.assertRaises(ValueError):
                lab.audit_row(r)
        r = self.row(30)
        r["calls"][0]["reply"]["available"] = True
        with self.assertRaises(ValueError):
            lab.audit_row(r)

    def test_no_double_use_or_unauthorized_calls(self):
        for index in (25, 36):
            r = self.row(index)
            r["calls"].append(self.row(36)["calls"][0])
            with self.assertRaises(ValueError):
                lab.audit_row(r)
        r = self.row(37)
        r["repeated"]["status"] = "requested"
        with self.assertRaises(ValueError):
            lab.audit_row(r)

    def test_stopped_worker_and_closed_tab(self):
        for stage, key, value in (
            ("first", "windows", 1),
            ("result", "before", "running"),
            ("result", "bytes", 42),
            ("result", "items", [["Mug · 100,001원", "OfferWatch"]]),
        ):
            r = self.row(3)
            r[stage][key] = value
            with self.assertRaises(ValueError):
                lab.audit_row(r)

    def test_framebuffer_not_browser_receipt(self):
        r = self.row(38)
        self.assertEqual(r["result"]["status"], "requested")
        self.assertEqual(lab.pixels(r["frames"])["longest"], 848)
        for index, t, label in (
            (30, 36, "exact"),
            (4, 47, "wrong"),
            (3, 50, "unknown"),
            (2, -1, "exact"),
            (41, -1, "blank"),
            (40, -5, "blank"),
        ):
            r = self.row(index)
            r["frames"][t][1] = label
            with self.assertRaises(ValueError):
                lab.audit_row(r)
        r = self.row(40)
        r["state"] = "running"
        with self.assertRaises(ValueError):
            lab.audit_row(r)
