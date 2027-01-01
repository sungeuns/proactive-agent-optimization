import json
from hashlib import sha256
from unittest import TestCase

from optional import voucher_store as store
from tools.sale_times import Invalid


class VoucherTest(TestCase):
    def test_guest_pairs_and_rejections(self):
        raw = store.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), store.PIN)
        data = store.verify(json.loads(raw))
        self.assertEqual(sum(len(r["variants"]) for r in data["cases"]), 56)
        for key, value in (("tax", 1), ("coupon_applied", False), ("total", 1)):
            copy = json.loads(raw)
            copy["cases"][0]["variants"]["small"]["coupon"][key] = value
            with self.assertRaises(Invalid):
                store.verify(copy)

    def test_non_monotone_cut_and_raise(self):
        rows = store.experiments(101000, 100000)
        self.assertEqual(rows["small"], (1000, 100000, False))
        self.assertEqual(rows["raise"], (4000, 100000, False))
        self.assertEqual(rows["lower"], (2000, 99000, False))
        self.assertNotIn("lower", store.experiments(100000, 96000))
