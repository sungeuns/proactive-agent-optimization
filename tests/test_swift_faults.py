"""Check Swift fault observations without opening a store or sending requests."""

import copy
import json
import unittest

from optional import swift_faults as lab
from tools import swift


class Faults(unittest.TestCase):
    def test_before_after_boundary(self):
        rows = lab.report()["cases"]
        self.assertEqual(
            {k for k, r in rows.items() if r["alerts"]}, {"control", "late"}
        )
        before = rows["plus_one"]
        after = rows["late"]
        self.assertEqual(before["amounts"][0], after["after_reply_unit"])
        self.assertGreater(
            after["after_reply_unit"] + after["amounts"][1], after["alerts"][0]
        )
        self.assertEqual(rows["shipping"]["amounts"][1], 4000)
        self.assertEqual(rows["reset"]["amounts"][0], 111000)

    def test_one_attempt_per_grant(self):
        data = lab.report()
        rows = data["cases"]
        self.assertEqual(
            data["regular_reads"] + sum(len(r["http"]) for r in rows.values()), 32
        )
        for r in rows.values():
            self.assertEqual(r["debit"], [2, 1])
            self.assertEqual(r["http"].count(207), 1)
            self.assertEqual(r["repeat_http"], 0)
        self.assertEqual(rows["stock"]["subcodes"], [200, 400])
        self.assertTrue(rows["stock"]["address_applied"])
        self.assertTrue(rows["stock"]["out_of_stock"])
        self.assertIsNone(rows["stock"]["amounts"])
        self.assertEqual(rows["lost"]["subcodes"], [200, 201])
        self.assertEqual(rows["lost"]["saved"], "spent")
        self.assertEqual(rows["stop"]["saved"], "stopped")

    def test_redaction(self):
        batch = swift.example_batch(0, 1)
        address, add = batch["responses"]
        address["body"]["shipping_address"]["email"] = "excluded"
        for error in (False, True):
            if error:
                add.update(
                    status=400,
                    body={
                        "code": "woocommerce_rest_product_out_of_stock",
                        "message": "excluded",
                    },
                )
            row = lab.receive(json.dumps(batch).encode())
            self.assertTrue(row["address_applied"])
            self.assertEqual(row["amounts"], None if error else [97500, 2500, 100000])
            raw = json.dumps(row)
            for key in ("example", "excluded", "Cart-Token", "04524", "LEAD-B"):
                self.assertNotIn(key, raw)

    def test_tampered_data_rejected(self):
        records = lab.report()
        for case, field, value in (
            ("plus_one", "alerts", [100000]),
            ("late", "alerts", []),
            ("stock", "subcodes", [200, 201]),
            ("stop", "saved", "sent"),
            ("lost", "repeat_http", 1),
            ("shipping", "debit", [2, True]),
            ("reset", "token", "excluded"),
        ):
            data = copy.deepcopy(records)
            data["cases"][case][field] = value
            with self.subTest(case=case), self.assertRaises(ValueError):
                lab.audit(data)
