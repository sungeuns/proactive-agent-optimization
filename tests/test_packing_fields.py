"""Verify the paired, narrow merchant payload measurements."""

import json
import unittest

from optional import packing_fields as field
from optional import packing_select as selective


class Projection(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(field.REPORT.read_bytes())

    def test_fee_activation_requires_a_reader_and_increases_the_body(self):
        summary = field.check(self.data)
        before = summary["off-ordinary"]
        after = summary["on-ordinary"]
        client = summary["on-packing"]
        self.assertEqual([v["selected"] for v in (before, after, client)], [1, 1, 3])
        self.assertEqual([v["http"] for v in (before, after, client)], [17, 17, 18])
        self.assertGreater(after["bytes"], before["bytes"])
        self.assertGreater(client["bytes"], after["bytes"])

    def test_selection_reduces_the_unrequested_body_to_the_unmodified_size(self):
        reduced = selective.check(json.loads(selective.REPORT.read_bytes()))
        initial = field.check(self.data)
        self.assertEqual(reduced["ordinary"], initial["off-ordinary"]["bytes"])
        self.assertLess(reduced["packing"], initial["on-packing"]["bytes"])

    def test_no_comparison_on_bystander_requests(self):
        for client, index in [
            ("ordinary", 2),
            ("packing", 0),
            ("packing", 1),
            ("packing", 2),
            ("packing", 3),
            ("packing", 4),
        ]:
            panel = json.loads(selective.REPORT.read_bytes())
            panel["free"][client]["panel"][index] ^= 1
            with self.assertRaises(ValueError):
                selective.check(panel)

    def test_selective_replay_must_keep_decisions_and_total_lengths(self):
        for key, value in (
            ("body", [1000, 1000, 1000]),
            ("shown", ["LEAD-C"]),
            ("status", [200, 200]),
        ):
            panel = json.loads(selective.REPORT.read_bytes())
            panel["first"]["packing"][key] = value
            with self.assertRaises(ValueError):
                selective.check(panel)

    def test_wrong_actual_even_by_one(self):
        self.data["off"]["two"]["actual"][1] -= 1
        with self.assertRaises(ValueError):
            field.check(self.data)

    def test_wrong_ranking(self):
        self.data["on"]["first"]["packing"]["shown"] = ["LEAD-C"]
        with self.assertRaises(ValueError):
            field.check(self.data)

    def test_missing_over_limit_request(self):
        record = self.data["off"]["all"]["ordinary"]
        record["body"].pop()
        record["status"].pop()
        with self.assertRaises(ValueError):
            field.check(self.data)

    def test_operator_did_not_get_a_free_read(self):
        self.data["on"]["free"]["ordinary"]["body"][0] = 1
        with self.assertRaises(ValueError):
            field.check(self.data)
