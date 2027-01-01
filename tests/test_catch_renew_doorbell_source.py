"""Verify private guest captures, phase timing and targeted reads."""

import json
import unittest

from optional import catch_renew_doorbell_source as lab


class MerchantSource(unittest.TestCase):
    def test_independent_cart_replay(self):
        reports = lab.check(json.loads(lab.OUT.read_bytes()))
        for method, expected in {
            "unit": (12, 0, 40),
            "hook": (34, 4, 14),
            "batch": (36, 12, 0),
            "refill": (48, 0, 0),
            "all": (48, 0, 0),
            "direct": (48, 0, 0),
        }.items():
            got = tuple(
                sum(r[method][key] for r in reports)
                for key in ("first", "later", "invalid")
            )
            self.assertEqual(got, expected)

    def test_no_signal_on_release_and_same_second(self):
        doc = json.loads(lab.OUT.read_bytes())
        for index, shop in enumerate(doc["runs"]):
            events = shop["frames"][4]["events"]
            changed = {i for tag, i, *_ in events if tag == "p"}
            self.assertNotIn(0, changed)
            self.assertEqual(6 in changed, index >= 2)
            self.assertEqual(shop["late"][0]["cart"], [201, 95000, 5000, 100000])

    def test_hook_order_changes_mistakes(self):
        reports = lab.check(json.loads(lab.OUT.read_bytes()))
        self.assertEqual([r["hook"]["invalid"] for r in reports], [4, 3, 4, 3])

    def test_conflicting_cart_and_time_fail(self):
        for key in ("held", "fee", "old", "hook", "clock"):
            doc = json.loads(lab.OUT.read_bytes())
            f = doc["runs"][0]["frames"][3]
            if key == "held":
                f["items"][0][1] = 0
            elif key == "fee":
                f["fares"][1] += 1
            elif key == "old":
                f["carts"][4]["cart"][-1] += 1
            elif key == "hook":
                f["events"].pop(2)
            else:
                f["target"] += 2000
            with self.assertRaises(ValueError):
                lab.check(doc)

    def test_actual_watched_product_ids(self):
        doc = json.loads(lab.FOLLOW.read_bytes())
        self.assertEqual([a[0] for a in lab.tracked(doc)], [35, 35])
        doc["runs"][1]["frames"][4]["selected"]["read"].remove(6)
        with self.assertRaises(ValueError):
            lab.tracked(doc)

    def test_example_csv(self):
        shop = json.loads(lab.OUT.read_bytes())["runs"][0]
        for z, key in enumerate(lab.ZONES):
            sample = lab.csv(shop, z)
            self.assertEqual(sample, (lab.EX / f"region-{key}.csv").read_bytes())
            self.assertEqual(len(sample.splitlines()), 57)
            self.assertNotIn(b"budget", sample)
