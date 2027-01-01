import json
import unittest

from optional import lantern_persist_broker as lab


class PersistBroker(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes())
        self.summary = self.data["summary"]
        self.trial = self.data["capture"]["trials"][1]

    def test_replay_independent_of_local_broker(self):
        lab.verify(self.data)
        self.assertEqual(self.data, json.loads(lab.render(self.data)))
        self.assertEqual(9, len(self.summary))
        self.assertEqual({512}, {arm["acks"] for arm in self.summary.values()})
        self.assertEqual(
            {53267}, {arm["seller_bytes"] for arm in self.summary.values()}
        )

    def test_session_resume_success_and_ack_can_still_miss_the_discount(self):
        rows = self.summary["trials_split_4"]["readers"]
        self.assertEqual(
            [0, 1], [x[2] for x in self.trial["readers"]["resume"]["connections"]]
        )
        self.assertEqual([1, 2, 3, 4], self.trial["readers"]["resume"]["queued"])
        self.assertEqual((0, 4), (rows["resume"]["eligible"], rows["resume"]["stale"]))
        self.assertFalse(rows["resume_focus"]["target"])
        self.assertTrue(rows["refresh_focus"]["target"])
        self.assertEqual(
            138, rows["refresh_focus"]["bytes"] - rows["resume_focus"]["bytes"]
        )
        self.assertEqual(4, rows["resume_then_focus"]["stale"])

    def test_grouping_filters_without_pacing_is_insufficient(self):
        for cap, count in ((4, 44), (8, 48), (24, 64)):
            with self.subTest(cap=cap):
                readers = self.summary[f"extra_split_{cap}"]["readers"]
                for name in ("snapshot", "bundled"):
                    self.assertEqual(count, readers[name]["current"])
                    self.assertEqual(count - 4, readers[name]["eligible"])
                for name in ("paged", "paced"):
                    self.assertEqual(64, readers[name]["current"])
                    self.assertEqual(60, readers[name]["eligible"])
                    self.assertEqual(6942, readers[name]["bytes"])
                self.assertEqual(cap >= 8, readers["resume_focus"]["target"])

    def test_single_campaign_and_full_history_cost(self):
        rows = self.summary["trials_split_default"]["readers"]
        for name, size in (("focus", 220), ("resume_focus", 1030), ("resume", 53381)):
            self.assertEqual(size, rows[name]["bytes"])
            self.assertTrue(rows[name]["target"])
        # The same revision arrives twice after re-subscribing with a full history.
        self.assertEqual(1, rows["refresh_focus"]["eligible"])
        self.assertEqual(8, rows["refresh_focus"]["queued"])
        self.assertEqual(1, rows["refresh_focus"]["retained"])
        self.assertEqual(0, rows["resume"]["stale"])

    def test_last_writer_changes_which_campaign_survives(self):
        for cap in ("4", "default"):
            before, after = [
                self.summary[f"trials_common{tail}_{cap}"]["readers"]["snapshot"]
                for tail in ("", "_last")
            ]
            self.assertFalse(before["target"])
            self.assertTrue(after["target"])
            self.assertEqual(1, before["current"])
            self.assertEqual(before["bytes"], after["bytes"])

    def test_reject_inconsistent_wire_count_ack_and_session_flag(self):
        for key, pos in (("seller", 0), ("acks", 461)):
            self.trial[key][pos] += 1
            with self.assertRaises(ValueError):
                lab.summarize(self.trial, "split", False, 4, False)
            self.trial[key][pos] -= 1
        self.trial["readers"]["resume"]["connections"][1][2] = 0
        with self.assertRaises(ValueError):
            lab.summarize(self.trial, "split", False, 4, False)

    def test_reject_stale_retention_and_early_queue_reordering(self):
        for name, source, old in (("focus", "retained", 398), ("resume", "queued", 2)):
            reader = self.trial["readers"][name]
            previous = reader[source][0]
            reader[source][0] = old
            with self.assertRaises(ValueError):
                lab.summarize(self.trial, "split", False, 4, False)
            reader[source][0] = previous

    def test_false_claim_or_edited_capture_fails_replay(self):
        self.summary["trials_split_4"]["readers"]["resume"]["target"] = True
        with self.assertRaises(ValueError):
            lab.verify(self.data)
        self.trial["acks"][0] = 16
        self.assertNotEqual(lab.CAPTURE_SHA256, lab.digest(self.data["capture"]))


if __name__ == "__main__":
    unittest.main()
