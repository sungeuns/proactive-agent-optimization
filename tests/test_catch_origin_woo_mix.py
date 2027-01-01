import json
import unittest

from optional import catch_origin_woo_mix as mix


class MixedIntent(unittest.TestCase):
    def test_all_mixtures(self):
        data = mix.analyze()
        self.assertEqual(data, json.loads(mix.FILE.read_bytes()))
        self.assertEqual(data["additional_baskets"], 0)
        for key in ("reuse", "clone"):
            for row in data[key]:
                count = row["new"]
                wrong = count if key == "reuse" else 100 - count
                self.assertEqual(row["native_old"] + row["native_miss"], wrong)
                self.assertEqual(row["flip_old"] + row["flip_miss"], 100 - wrong)
                self.assertEqual(
                    row["coupon_edits"] + row["sku_edits"], min(wrong, 101 - wrong)
                )

    def test_exceptions_do_not_depend_on_sku_order(self):
        items = ["one", "two", "three", "four", "five"]
        for domain in (items, items[::-1]):
            self.assertEqual(
                mix.encode_labels(domain, False, {"one"}), (False, ("one",))
            )
            self.assertEqual(mix.encode_labels(domain, True, {"one"}), (True, ("one",)))
            self.assertEqual(
                mix.encode_labels(domain, False, {"two", "three", "four"}),
                (False, ("four", "three", "two")),
            )
            with self.assertRaises(ValueError):
                mix.encode_labels(domain, False, {"six"})
            with self.assertRaises(ValueError):
                mix.encode_labels(domain + ["one"], False, set())
