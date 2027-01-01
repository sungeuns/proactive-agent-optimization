import json
import unittest

from optional import stream_woo as trial
from tools.sale_times import Invalid


class DeviceLoad(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(trial.REPORT.read_bytes())
        self.rows = trial.grade(self.report)

    def test_queue_and_deadline(self):
        self.assertEqual(len(self.rows), 17)
        for row in self.rows:
            self.assertEqual(
                row["devices"],
                row["verified"][-1]
                + row["late_low"]
                + row["late_high"]
                + row["not_started"],
            )
            self.assertEqual(row["verified"], sorted(row["verified"]))
            chains = row["devices"] * (1 + row["retry"]) - row["not_started"]
            self.assertEqual(row["calls"], chains * 3)
            self.assertEqual(row["sent"], chains * 174)
            self.assertGreater(row["received"], chains * 4000)
        self.assertEqual(self.rows[0]["verified"][-1], 1)

    def test_fresh_retries(self):
        for r in self.rows:
            if r["retry"]:
                self.assertEqual((r["devices"], r["calls"]), (10, 60))
                self.assertEqual(r["verified"][0], 0)
        case = self.report["cases"][5]
        case["visits"][0]["lost"] = False
        with self.assertRaises(Invalid):
            trial.summarize(case)

    def test_not_started(self):
        for k in (9, 10, 11, 12):
            self.assertGreater(self.rows[k]["not_started"], 0)
            self.assertLess(self.rows[k]["calls"], 300)
        case = self.report["cases"][9]
        case["visits"][-1]["began"] = 0
        with self.assertRaises(Invalid):
            trial.summarize(case)

    def test_identifiers_and_totals(self):
        for c in self.report["cases"]:
            for v in c["visits"]:
                self.assertLessEqual(
                    set(v),
                    {
                        "device",
                        "issued",
                        "began",
                        "skipped",
                        "returned",
                        "done",
                        "codes",
                        "values",
                        "lost",
                        "sent",
                        "received",
                    },
                )
        r = self.report["cases"][0]
        r["unique"] = 0
        with self.assertRaises(Invalid):
            trial.summarize(r)
        r["unique"] = 1
        r["visits"][0]["values"][-1] += 1
        with self.assertRaises(Invalid):
            trial.summarize(r)
