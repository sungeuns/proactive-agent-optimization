"""Regression and corruption tests for delayed SKU observations."""

import json
import unittest

from optional import catch_renew_saves as lab


def grab(name="partial"):
    return json.loads((lab.shelf.DATA / f"catch-renew-saves-{name}.json").read_bytes())


class SavedTests(unittest.TestCase):
    def test_both_shops(self):
        for name, scores in lab.verify().items():
            partial = name == "partial"
            self.assertEqual(scores["unknown"], 0)
            self.assertEqual(
                (scores["confirmed"], scores["blank"]), (14, 0) if partial else (13, 1)
            )
            self.assertEqual(scores["php"], 64 if partial else 62)
            for mode, row in scores["modes"].items():
                hit, extra, repeat = {
                    "price": (6, 4, 3),
                    "all": (8, 2, 2),
                    "once": (7, 0, 0),
                    "after": (10, 0, 0),
                    "wait": (7 if partial else 5, 0, 0),
                    "reload": (10, 0, 0),
                    "merge": (10, 0, 0),
                }[mode]
                self.assertEqual(
                    (row["hit"], row["outside"], row["duplicate"], row["miss"]),
                    (hit, extra, repeat, 10 - hit),
                )
            self.assertEqual(scores["modes"]["merge"]["extra"], 183 if partial else 279)
            self.assertEqual(scores["modes"]["reload"]["extra"], 440)
            self.assertEqual(scores["modes"]["after"]["bytes"], 846)
            self.assertEqual(scores["new_worker"], 14)
            self.assertLessEqual(scores["max_gap"], 150)
            self.assertGreater(scores["duration"][0], 1000)
            self.assertGreater(scores["margin"][0], 0)

    def test_save_source_is_not_an_alert(self):
        for n in (0, 1, 2, 3, 4, 5, 6, 7):
            d = grab()
            d["observations"][n][4][3][1] += 3000
            with self.assertRaises(ValueError):
                lab.validate(d, "partial")

    def test_revisions_and_public_evidence(self):
        for mode in ("merge", "reload"):
            for index in (1, 2):
                d = grab()
                d["trial"]["reads"][mode][7][-1][index] += 1
                with self.assertRaises(ValueError):
                    lab.validate(d, "partial")
        d = grab()
        d["trial"]["reads"]["merge"][7][-1][3][1][2] += 1
        with self.assertRaises(ValueError):
            lab.validate(d, "partial")

    def test_fresh_catalog_with_an_old_receipt(self):
        d = grab()
        events = d["trial"]["records"]["after"]
        events[3][2]["event"]["items"] = events[1][2]["event"]["items"]
        with self.assertRaises(ValueError):
            lab.validate(d, "partial")

    def test_cart_held_if_tampered(self):
        for idx in (0, 1, 2, 3):
            d = grab()
            d["trial"]["reads"]["merge"][8][-1][idx] = 0
            with self.assertRaises(ValueError):
                lab.validate(d, "partial")

    def test_uncertain_pixels_are_not_hits(self):
        d = grab()
        proof = d["trial"]["cases"][1]["visual"]["merge"]
        proof["altered"][0][1] = proof["expected"]
        self.assertEqual(lab.validate(d, "partial")["modes"]["merge"]["hit"], 9)
        for code, seq in proof["frames"]:
            if code == proof["expected"]:
                del seq[2:-2]
        r = lab.validate(d, "partial")
        self.assertEqual(r["modes"]["merge"]["hit"], 5)
        self.assertEqual(r["confirmed"], 13)

    def test_no_mistaking_unknown_for_silence(self):
        d = grab("total")
        p = d["trial"]["cases"][1]["visual"]["wait"]
        p["frames"][0][0] = "8" * 64
        with self.assertRaises(ValueError):
            lab.validate(d, "total")

    def test_order_and_session_guards(self):
        for name in ("before", "after", "sessions", "callbacks"):
            d = grab()
            d["trial"][name] += 1
            with self.assertRaises(ValueError):
                lab.validate(d, "partial")
