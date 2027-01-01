"""Offline evidence, registration binding, price changes and gap controls."""

import csv
import io
import unittest
from itertools import product
from unittest.mock import patch

from optional import catch_renew_livecross_store as store


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.shop = store.read()["sessions"][0]
        self.rows = self.shop["rows"]

    def test_offline_verification_does_not_launch_shop(self):
        with patch.object(
            store.capture.subprocess, "check_output", side_effect=AssertionError
        ):
            doc = store.compute()
        self.assertEqual(sum(doc["cartsEach"].values()), 168)
        self.assertEqual(doc["cartsEach"]["available"], 158)
        first, second = doc["zones"].values()
        self.assertEqual([x[0] for x in first["events"]], [4, 10, 13, 27, 30, 34, 41])
        self.assertEqual([x[0] for x in second["events"]], [4, 27, 30, 41])
        self.assertEqual(first["events"][3], [27, 26, 99998])
        self.assertEqual(second["events"][2], [30, 30, 100000])
        self.assertEqual(
            second["detection"]["endpoints"], {"hits": 2, "missed": 2, "false": 1}
        )
        for z in doc["zones"].values():
            self.assertEqual(
                z["priceMismatches"],
                {
                    "parent": 21,
                    "variant": 5,
                    "identity": 4,
                    "feeOnly": 2,
                    "stockOnly": 2,
                    "seller": 0,
                },
            )
            self.assertEqual(z["methods"]["cartVeto"]["spurious"], 1)
            self.assertEqual(z["explore"]["pairs"]["windows"], 861)
            self.assertEqual(sum(z["explore"]["drop"]["cut"].values()), 11480)
            self.assertEqual(z["explore"]["drop"]["bridge"]["spurious"], 86)

    def test_isolating_reservations_and_surcharges(self):
        summary = store.compute()["summary"]
        self.assertEqual([summary["windows"], summary["eligible"]], [38, 11])
        methods = summary["methods"]
        self.assertEqual(methods["feeOnly"], {"exact": 11, "quiet": 23, "spurious": 4})
        self.assertEqual(
            methods["stockOnly"], {"exact": 9, "missed": 2, "quiet": 26, "spurious": 1}
        )
        self.assertEqual(methods["seller"], {"exact": 11, "quiet": 27})
        self.assertEqual(
            methods["cartVeto"], {"exact": 9, "quiet": 25, "missed": 2, "spurious": 2}
        )

    def test_checkout_draft_cleanup_and_drift(self):
        self.shop["end"]["data"] = [0, 1, 0]
        with self.assertRaisesRegex(ValueError, "cleanup"):
            store.inspect(self.shop, False)
        self.rows[2]["read"]["start"] = self.rows[2]["change"]["end"]
        with self.assertRaisesRegex(ValueError, "Unordered"):
            store.inspect(self.shop, False)

    def test_cart_option_cannot_be_discarded(self):
        guest = self.rows[20]["carts"]["04524-OW-Q"]["data"]
        self.assertEqual(guest["sku"], "OW-Q")
        self.assertEqual(guest["total"], 99000)
        self.assertIsNone(store.price(self.rows[20], "04524", "cart"))
        guest["variation"][0]["value"] = "queen"
        with self.assertRaisesRegex(ValueError, "cart identity"):
            store.inspect(self.shop, False)

    def test_fee_and_held_are_not_visible_in_plain_option_price(self):
        self.assertEqual(store.price(self.rows[11], "04524", "identity"), 100000)
        self.assertEqual(store.price(self.rows[11], "04524", "cart"), 100001)
        self.assertEqual(store.price(self.rows[14], "04524", "identity"), 99999)
        self.assertIsNone(store.price(self.rows[14], "04524", "cart"))
        self.rows[14]["read"]["data"]["seller"]["OW-Q"]["quote"]["04524"] = 99999
        with self.assertRaisesRegex(ValueError, "merchant totals"):
            store.inspect(self.shop, False)

    def test_receipt_fee_zone_and_amount(self):
        guest = self.rows[33]["carts"]["63122-OW-Q"]["data"]
        self.assertEqual(guest["total"], 100001)
        guest.update(total=100000, shipping=4000)
        with self.assertRaisesRegex(ValueError, "cart identity"):
            store.inspect(self.shop, False)

    def test_export_missing_options_do_not_shift_columns(self):
        for zone in store.ZONES:
            raw = store.table(self.shop, zone)
            values, wakes = store.replay.parse(raw)
            self.assertEqual(wakes, store.WAKE)
            self.assertEqual(len(values), 42)
            lines = list(csv.reader(io.StringIO(raw.decode("ascii"))))
            self.assertEqual(lines[0], ["revision", "watched", "other", "wake"])
            self.assertEqual(lines[21], ["21", "", "", "1"])
            self.assertEqual(lines[15][1], "")
            self.assertTrue(lines[15][2])
            self.assertEqual(lines[-1][3], "1")
            self.assertEqual(store.packets(self.shop, zone)[0], values)
        with self.assertRaises(ValueError):
            store.table(self.shop, "12345")

    def test_capsule_rejects_forged_first_price(self):
        self.rows[0]["read"]["data"]["api"]["OW-Q"]["unit"] = 95001
        with self.assertRaisesRegex(ValueError, "variation"):
            store.inspect(self.shop, False)

    def test_alternate_installation(self):
        other = store.read()["sessions"][1]
        self.assertNotEqual(self.shop["setup"]["data"], other["setup"]["data"])
        for zone in store.ZONES:
            self.assertEqual(store.table(self.shop, zone), store.table(other, zone))
        with self.assertRaisesRegex(ValueError, "order"):
            store.inspect(other, False)

    def test_artifact_and_sources(self):
        with patch.object(type(store.capture.OUT), "read_bytes", return_value=b"{}"):
            self.assertRaisesRegex(ValueError, "evidence", store.read)
            self.assertRaisesRegex(ValueError, "Supplement", store.additional)
        doc = store.read()
        doc["sources"].clear()
        with self.assertRaisesRegex(ValueError, "sources"):
            store.audit(doc, store.additional())


class TransitionTests(unittest.TestCase):
    def test_equal_total_after_interruption(self):
        ext = store.verify_return(store.additional())
        self.assertEqual(ext["carts"], 37)
        self.assertEqual(
            ext["totals"],
            {
                "same": 2,
                "equal": 6,
                "equalNotOriginal": 4,
                "lower": 1,
                "none": 6,
                "new": 2,
            },
        )
        outcomes = ext["outcomes"]
        for key in ("release", "restored"):
            self.assertIsNone(outcomes[key][1])
        for key in ("again", "freight"):
            self.assertEqual(outcomes[key][1], (4, 100000))
        self.assertEqual(outcomes["cheaper"][1], (2, 99000))

    def test_missing_interior_cannot_invent_a_new_event(self):
        values = [100001, None, 100000]
        self.assertIsNone(store.live(values, 1, 3))
        self.assertTrue(store.endpoint(values, 1, 3))
        result = store.all_intervals(values)
        self.assertEqual(result["drop"]["bridge"], {"spurious": 1})
        self.assertEqual(result["drop"]["cut"], {"quiet": 1})

    def test_exhaustive_forward_vs_reverse(self):
        # Initialize at every combination of above, below, equal and unavailable.
        for values in product((None, 99999, 100000, 100001), repeat=6):
            last = None
            for i, amount in enumerate(values[1:], 1):
                if amount is None or amount > 100000:
                    last = None
                elif values[i - 1] is not None and values[i - 1] > 100000:
                    last = i + 1
                truth = None if last is None else (last, amount)
                self.assertEqual(store.live(values, 1, i + 1), truth)
                if truth:
                    continue
                for j in range(1, i):
                    masked = (*values[:j], None, *values[j + 1 :])
                    self.assertIsNone(store.live(masked, 1, i + 1))

    def test_initial_entry_and_duplicate(self):
        values = [100001, 100000, 99000, 100001, 99999, 99999]
        self.assertEqual(store.first(values, 1, 6), (2, 100000))
        self.assertEqual(store.live(values, 1, 6), (5, 99999))
        self.assertIsNone(store.live(values, 5, 6))
        self.assertIsNone(store.live(values, 1, 4))
        self.assertIsNone(store.live(values, 1, 6, cap=99000))


if __name__ == "__main__":
    unittest.main()
