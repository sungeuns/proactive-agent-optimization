"""Which declared terms unblock the Korean quick start?"""

import json
import unittest

from tools.catalog_audit import audit
from tools.prepare_catalog import ROOT, prepare

SOURCE = ROOT / "examples/catalog-policy.json"
WHEN = "2030-01-01T09:00:00+09:00"
BASE = {"version": 1, "observed_at": WHEN, "scope": "KRW-KR-all-in"}
ALL = {"through_zone": "Asia/Seoul", "price_instant": True, "fixed_shipping": "20000"}


class KoreanCatalog(unittest.TestCase):
    def test_declarations_do_not_substitute_for_one_another(self):
        raw = SOURCE.read_bytes()
        for flags, passed, available in (
            ([], 2, 1),
            (["through_zone", "price_instant"], 2, 1),
            (["fixed_shipping"], 2, 1),
            (["through_zone", "fixed_shipping"], 4, 2),
            (["price_instant", "fixed_shipping"], 3, 2),
            (list(ALL), 5, 3),
        ):
            with self.subTest(flags=flags):
                result = audit(raw, **BASE, **{k: ALL[k] for k in flags})
                selected = result["selected"]
                self.assertEqual(result["missing_shipping"], 3)
                self.assertEqual(result["missing_shipping_by_deadline"]["date_only"], 2)
                self.assertEqual(selected["rows_passing"], passed)
                self.assertEqual(selected["available_at_observation"], available)
                self.assertEqual((result["lost"], result["gained"]), (0, passed - 2))
                self.assertEqual(selected["whole_file_passes"], passed == 5)

    def test_price_boundary_and_conflicting_shipping(self):
        raw = SOURCE.read_bytes()
        snapshot = json.loads(prepare(raw, **BASE, **ALL))
        offers = {p["sku"]: p["offers"] for p in snapshot["blocks"][0]["hasVariant"]}
        for sku in ("Q", "K", "S"):
            self.assertEqual(offers[sku]["validThrough"], "2030-01-02T00:00:00+09:00")
        q = offers["Q"]
        fee = q["shippingDetails"]["shippingRate"]["value"]
        self.assertEqual(int(q["price"]) + int(fee), 700000)
        report = audit(raw, **BASE, **{**ALL, "fixed_shipping": "0"})
        self.assertEqual((report["gained"], report["lost"]), (3, 2))
        self.assertFalse(report["selected"]["whole_file_passes"])
