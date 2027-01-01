"""All checks use captured data only. No database, PHP or network required."""

import unittest
from unittest.mock import patch

from optional import catch_renew_quietbell_store as store


class PrimaryTests(unittest.TestCase):
    def setUp(self):
        self.doc = store.read()
        self.rows = self.doc["session"]["records"]

    def test_baseline_and_recovery(self):
        report = store.audit(self.doc)
        self.assertEqual(report["carts"], 244)
        self.assertEqual(report["stockRejected"], 102)
        self.assertEqual(report["expired"], 54)
        self.assertEqual(report["overruns"], 0)
        modes = report["modes"]
        self.assertEqual(
            [m["onTime"] for m in modes.values()], [16, 8, 9, 10, 13, 15, 16]
        )
        self.assertEqual(modes["full"]["posts"], modes["fields"]["posts"])
        self.assertEqual(modes["fields"]["queries"], 790)
        self.assertEqual(modes["full"]["queries"], 2041)
        self.assertEqual(modes["guard"]["late"][0][:2], [11, 15])
        self.assertEqual(modes["probe"]["late"][0][:2], [18, 20])
        self.assertFalse(modes["probe"]["lost"])
        self.assertEqual(modes["hooks"]["errors"]["unavailable"], 4)

    def test_extension_forces_another_timer_without_early_publication(self):
        for key in ("timer", "journal"):
            self.assertIn(key, self.rows[35]["checked"])
            self.assertNotIn(key, self.rows[35]["posts"])
            self.assertGreater(
                self.rows[35]["checked"][key]["data"]["timer"]["value"], 0
            )
            self.assertEqual(self.rows[54]["posts"][key]["totals"][0], 101000)
            self.assertEqual(self.rows[58]["posts"][key]["totals"][0], 100000)
        self.assertNotIn("hooks", self.rows[54]["posts"])

    def test_counter_and_direct_helper_are_distinct(self):
        self.assertEqual(self.rows[1]["change"]["data"]["events"], [])
        self.assertNotIn("journal", self.rows[1]["checked"])
        self.assertIn("probe", self.rows[1]["checked"])
        self.assertIn("journal", self.rows[11]["checked"])
        self.assertNotIn("hooks", self.rows[11]["checked"])
        self.assertNotIn("journal", self.rows[18]["checked"])
        self.assertIn("fields", self.rows[18]["checked"])

    def test_hooks_coalesced(self):
        self.assertEqual(len(self.rows[7]["change"]["data"]["events"]), 4)
        self.assertEqual(len(self.rows[21]["change"]["data"]["events"]), 6)
        self.assertEqual(set(self.rows[21]["posts"]), {"journal"})
        self.assertNotIn("fields", self.rows[21]["checked"])

    def test_an_old_total_becoming_right_again_is_not_a_publication(self):
        result = store.audit(self.doc)["modes"]["hooks"]
        self.assertIn(1, result["lost"])
        self.assertIn(2, result["lost"])

    def test_public_body_cannot_contain_extra_private_fields(self):
        self.rows[8]["posts"]["fields"]["cap"] = 100000
        with self.assertRaisesRegex(ValueError, "public payload"):
            store.audit(self.doc)

    def test_nonexistent_hook_is_not_credited(self):
        self.rows[11]["change"]["data"]["native"] = True
        with self.assertRaisesRegex(ValueError, "hook"):
            store.audit(self.doc)

    def test_counter_rollback(self):
        self.rows[16]["probe"]["data"]["revision"]["value"] = 0
        with self.assertRaisesRegex(ValueError, "revision"):
            store.audit(self.doc)

    def test_mismatched_post_or_cart_rejected(self):
        self.rows[22]["carts"]["04524-OW-S"]["data"]["total"] += 1
        with self.assertRaisesRegex(ValueError, "guest total"):
            store.audit(self.doc)

    def test_no_early_check(self):
        self.rows[34]["checked"]["timer"] = self.rows[35]["checked"]["timer"]
        with self.assertRaisesRegex(ValueError, "inconsistent wake"):
            store.audit(self.doc)

    def test_no_meter_forgery(self):
        self.rows[8]["probe"]["data"]["held"]["queries"] = -1
        with self.assertRaisesRegex(ValueError, "meter"):
            store.audit(self.doc)


class WarmTests(unittest.TestCase):
    def test_ambient_cache_drift(self):
        with patch.object(
            store.capture.subprocess, "check_output", side_effect=AssertionError
        ):
            report = store.compute()
        warm = report["warm"]
        self.assertEqual(len(warm["reads"]), 18)
        self.assertEqual(len(warm["wrong"]["cached"]), 17)
        self.assertFalse(warm["wrong"]["flush"])
        self.assertFalse(warm["wrong"]["fields"])
        for key in ("pair", "select"):
            self.assertEqual(len(report[key]), 2)
            for row in report[key]:
                self.assertGreater(row["bootMs"], 0)
                self.assertLess(row["bootMs"], row["flushMs"])

    def test_serial_order_and_scope(self):
        doc = store.evidence(store.pair.OUT, store.PAIR)
        _, truth = store.audit_warm(store.evidence(store.warm.OUT, store.WARM))
        pair = doc["sessions"][0]["rows"][0]
        pair["flush"]["start"] = pair["fresh"]["end"] - 1
        with self.assertRaisesRegex(ValueError, "chronology"):
            store.audit_pair(doc, truth)

    def test_skipping_changed_fields(self):
        doc = store.evidence(store.selective.OUT, store.SELECT)
        warm, truth = store.audit_warm(store.evidence(store.warm.OUT, store.WARM))
        doc["sessions"][0]["rows"][1]["flush"]["data"]["value"]["refresh"] = False
        with self.assertRaisesRegex(ValueError, "paired totals"):
            store.audit_pair(doc, truth, warm["reads"])

    def test_digest(self):
        with patch.object(type(store.capture.OUT), "read_bytes", return_value=b"{}"):
            self.assertRaisesRegex(ValueError, "receipt", store.read)
            self.assertRaisesRegex(
                ValueError, "digest", store.evidence, store.warm.OUT, store.WARM
            )


if __name__ == "__main__":
    unittest.main()
