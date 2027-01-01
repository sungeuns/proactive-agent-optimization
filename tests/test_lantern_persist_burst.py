import json
import unittest

from optional import lantern_persist_burst as lab


class PersistBurst(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(lab.REPORT.read_bytes())
        self.rows = {
            (item["updates"], item["devices_per_mode"]): item
            for item in self.data["summary"]
        }

    def test_offline_verifier_and_all_measured_receivers(self):
        lab.verify(self.data)
        self.assertEqual(set(lab.CASES), set(self.rows))
        for item in self.rows.values():
            self.assertEqual(item["per_reader"]["reset"], 343)
            self.assertEqual(item["per_reader"]["fresh"], 226)
            self.assertEqual(item["per_reader"]["resume"], 199 + 109 * item["updates"])

    def test_same_interest_per_reader_crossover(self):
        for first, factor in ((30, 10), (313, 100)):
            for n in (first - 1, first):
                row = self.rows[n, 4]["per_reader"]
                self.assertEqual(row["resume"] >= factor * row["reset"], n == first)
        row = self.rows[1, 4]["per_reader"]
        self.assertLess(row["resume"], row["reset"])

    def test_publisher_once_per_policy_changes_threshold(self):
        for devices in (4, 9, 10):
            row = self.rows[512, devices]
            total = row["publisher_plus_readers"]
            self.assertEqual(total["resume"] >= 10 * total["reset"], devices == 10)
            self.assertEqual(row["minimum_devices_model"], {"10": 10, "100": 255})
        self.assertIsNone(self.rows[8, 4]["minimum_devices_model"]["10"])
        for count in (254, 255):
            self.assertEqual(
                55891 + count * 56007 >= 100 * (55891 + count * 343), count == 255
            )

    def test_identical_latest_state_but_no_earlier_promotion_in_snapshot(self):
        for run in self.data["capture"]["runs"]:
            expected = lab.FINAL - 2
            for name, readers in run["readers"].items():
                for r in readers:
                    self.assertEqual(r["revisions"][-1], lab.FINAL)
                    self.assertEqual(
                        expected in r["revisions"], name == "resume" and run["n"] >= 3
                    )
        self.assertEqual(
            [json.loads(lab.offer(lab.FINAL + i))["amount"] for i in (-2, -1, 0)],
            [105000, 120100, 110000],
        )

    def test_detect_missing_or_stale_replay_and_forged_grant(self):
        run = self.data["capture"]["runs"][1]
        item = run["readers"]["resume"][-1]
        item["wire"][-1][2] = 0
        with self.assertRaises(ValueError):
            lab.grade(run, 8, 4)
        item["wire"][-1][2] = 1
        item["revisions"].pop()
        with self.assertRaises(ValueError):
            lab.grade(run, 8, 4)

    def test_reject_omitted_publisher_bytes_or_invented_reader(self):
        run = self.data["capture"]["runs"][1]
        previous = run["publisher"][1]
        run["publisher"][1] = 0
        with self.assertRaises(ValueError):
            lab.grade(run, 8, 4)
        run["publisher"][1] = previous
        self.rows[512, 4]["devices_per_mode"] = 255
        with self.assertRaises(ValueError):
            lab.verify(self.data)


if __name__ == "__main__":
    unittest.main()
