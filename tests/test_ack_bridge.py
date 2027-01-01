import json
import unittest

from optional import ack_bridge as a


class AckBridge(unittest.TestCase):
    def setUp(self):
        self.log = json.loads(a.REPORT.read_bytes())

    def test_receipt_has_only_the_public_line_identifier(self):
        payload = a.event(1800000000123, 0)
        other = a.event(1800000000123, 1)
        self.assertIn("total", json.loads(payload))
        self.assertNotIn("total", json.loads(other))
        receipt = a.ack(payload)
        self.assertRegex(receipt, rb'^\{"ack":"[0-9a-f]{64}"\}\n$')
        self.assertEqual(len(receipt), 75)
        self.assertNotEqual(receipt, a.ack(other))

    def test_all_paths_replayed(self):
        self.assertEqual(a.report(self.log["runs"]), self.log)
        for method, lost, extra, sends in (
            ("early", 21, 18, 147),
            ("file", 3, 18, 165),
            ("commit", 0, 0, 168),
        ):
            row = self.log["summary"][method]
            self.assertEqual(row["accepted"], 129)
            self.assertEqual(row["acknowledged_missing"], lost)
            self.assertEqual(row["extra_rows"], extra)
            self.assertEqual(row["sent"], sends)
            self.assertEqual(row["replies"] * 75, row["reply_bytes"])
            self.assertEqual(row["discarded"], 18)

    def test_storage_error_and_response_are_checked_separately(self):
        for run in self.log["runs"]:
            for method, trial in run["trials"].items():
                msg = trial["phases"]["write_error"]
                self.assertTrue(trial["marks"][-1].startswith("error:"))
                self.assertNotIn(msg["sent"][0], trial["stored"]["write_error"])
                self.assertEqual(bool(msg["ack"]), method != "commit")

    def test_reject_spurious_ack_and_altered_cost(self):
        trial = self.log["runs"][0]["trials"]["commit"]
        trial["phases"]["write_error"]["ack"].append([42, 1])
        with self.assertRaises(ValueError):
            a.grade("commit", trial)
        trial["phases"]["write_error"]["ack"].clear()
        trial["phases"]["retry_no_reply"]["bytes"] -= 1
        with self.assertRaises(ValueError):
            a.grade("commit", trial)

    def test_reject_unexplained_missing_rows(self):
        trial = self.log["runs"][0]["trials"]["file"]
        trial["stored"]["final"].pop()
        with self.assertRaises(ValueError):
            a.grade("file", trial)
