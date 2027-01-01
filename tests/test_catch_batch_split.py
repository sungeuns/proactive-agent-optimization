"""Offline checks for fixed enrollment, actual request scope, and expiring inventory."""

import copy
import json
import unittest

from optional import catch_batch_split as trial


class SplitShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(trial.FILE.read_bytes())

    def test_two_visits_same_budget(self):
        actual = trial.verify(self.doc)
        for name, row in actual.items():
            self.assertEqual(row["rest"], 4 + 3 * row["carts"])
            self.assertEqual(row["candidates"], 200)
            self.assertEqual(row["carts"] + row["unissued"], 200)
            self.assertEqual(row["visit_1"] + row["visit_2"], row["timely"])
            self.assertEqual(row["visit_2"] > 0, name == "split")
        self.assertLess(actual["split"]["bytes"], actual["full"]["bytes"])

    def test_no_second_registration(self):
        row = copy.deepcopy(self.doc["rows"][1])
        row["summary"]["claimed"] = 1
        with self.assertRaises(ValueError):
            trial.score(row, self.doc["bodies"], self.doc["ids"])

    def test_equal_request_prefix_and_timing(self):
        for row in self.doc["rows"]:
            received = []
            for visit in row["visits"]:
                view = visit["trial"]
                on_time = []
                for wave in view["waves"]:
                    for reply in wave["reports"]:
                        on_time.append(
                            reply["response"]["status"] == "verified"
                            and reply["received"] <= view["slot"] + 2500
                        )
                received.append(on_time)
            if row["method"] == "full":
                self.assertEqual([sum(v) for v in received], [76, 0])
                self.assertEqual(len(received[0]), 78)
                self.assertEqual(sum((received[0] + received[1])[:78]), 76)
            else:
                self.assertEqual([sum(v) for v in received], [50, 50])
                self.assertEqual(sum((received[0] + received[1])[:78]), 78)

    def test_unmodified_response(self):
        row = copy.deepcopy(self.doc["rows"][1])
        first, second = row["visits"]
        second["trial"]["body"] = first["trial"]["body"]
        with self.assertRaises(ValueError):
            trial.score(row, self.doc["bodies"], self.doc["ids"])

    def test_full_fetch_with_filtered_scan_rejected(self):
        row = copy.deepcopy(self.doc["rows"][1])
        row["visits"][0]["query"] = self.doc["rows"][0]["visits"][0]["query"]
        with self.assertRaises(ValueError):
            trial.score(row, self.doc["bodies"], self.doc["ids"])

    def test_no_second_chance_for_full_list(self):
        row = copy.deepcopy(self.doc["rows"][0])
        first, second = row["visits"]
        self.assertEqual(first["selected"]["skus"], trial.SKUS)
        self.assertEqual(second["selected"]["skus"], [])
        second["selected"]["skus"] = [trial.SKUS[-1]]
        with self.assertRaises(ValueError):
            trial.score(row, self.doc["bodies"], self.doc["ids"])

    def test_short_sale_counterexamples(self):
        for row in self.doc["rows"]:
            n = 100 if row["method"] == "full" else 50
            self.assertEqual(trial.transient(self.doc, row, (0,)), [n, 0])
            self.assertEqual(trial.transient(self.doc, row, (1,)), [0, n])
            self.assertEqual(trial.transient(self.doc, row, (0, 1)), [n, 100 - n])

    def test_deadline_boundaries_do_not_move(self):
        row = copy.deepcopy(self.doc["rows"][1])
        trial_row = row["visits"][1]["trial"]
        trial_row["waves"][0]["reports"][0]["response"]["until_ms"] += 1
        with self.assertRaises(ValueError):
            trial.score(row, self.doc["bodies"], self.doc["ids"])


if __name__ == "__main__":
    unittest.main()
