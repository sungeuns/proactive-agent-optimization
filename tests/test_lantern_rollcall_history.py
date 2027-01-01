"""Independent boundary cases for anonymous list cost replay."""

import json
import unittest

from optional import lantern_rollcall_history as r


class RollcallHistory(unittest.TestCase):
    def test_lag_is_not_authority_and_loss_is_billed(self):
        days = [0, 1, 2, 3]
        self.assertEqual(
            r.play(days, "3003", 0, "id"), ([(1, 1), (2, 2), (3, 3)], [3], 3)
        )
        self.assertEqual(
            r.play(days, "3003", 0, "id_lag"), ([(1, 0), (2, 1), (3, 2)], [1], None)
        )
        self.assertEqual(
            r.play(days, "3003", 0, "id_loss"), ([(1, 1), (2, None), (3, 3)], [2, 3], 3)
        )
        self.assertEqual(r.play(days, "3223", 0, "id")[2], None)
        self.assertEqual(r.play(days, "3113", 0, "branch")[2], None)
        self.assertEqual(r.play(days, "3113", 0, "id")[2], 3)

    def test_repeat_date_and_retry_policy(self):
        days = [0, 1, 1, 3]
        self.assertEqual(r.play(days, "3013", 0, "direct"), ([], [1, 2], None))
        self.assertEqual(r.play(days, "3013", 0, "direct", wait=1), ([], [1, 3], 3))
        self.assertEqual(
            r.play(days, "3013", 0, "retry_id"), ([(2, 2), (3, 3)], [1, 3], 3)
        )
        self.assertEqual(r.play(days, "3033", 2, "id"), ([(3, 3)], [3], 3))

    def test_sampling_without_replacement(self):
        # With one potential reader, eight of nine subscriptions cover it 8/9 of the time.
        cost = r.costs({(1, 14): 1, (9, 0): 1}, 9)
        self.assertEqual(cost["shared"], [2, 526])
        self.assertEqual(cost["separate"], [10, 2574])
        self.assertEqual(cost["8"], [1.889, 496])
        self.assertEqual(cost["1"], [1.111, 286])

    def test_detail_and_shard_scope(self):
        days = [1, 2]
        files = [[0, 0, 0, 0, 0, [0, 9], [0, 99]]] * 2
        shards = [[10, 20], [11, 21]]
        groups = [[0, [20, 50], [["23", 2]], 2], [1, [20, 50], [["23", 1]], 1]]
        s = r.score(days, files, shards, groups, 0, "shard")
        self.assertEqual(s["found"], 5)
        self.assertEqual(s["cost"]["shared"], [5, 5 * 256 + 20 + 21 + 3 * 50])
        self.assertEqual(s["cost"]["separate"], [10, 10 * 256 + 4 * 20 + 21 + 5 * 50])
        shared = r.score(days, files, shards, groups, 0, "id")
        self.assertEqual(shared["cost"]["shared"], [4, 4 * 256 + 99 + 3 * 50])

    def test_pinned_data_and_cross_checks(self):
        raw = r.verify()
        self.assertEqual([len(raw[k]["files"]) for k in ("oct", "dec")], [17, 14])
        m = json.loads(r.OUT.read_bytes())["metrics"]
        self.assertEqual(m["0"]["holdout"]["direct"]["enrolled"], 69)
        self.assertEqual(m["0"]["dec"]["direct"]["enrolled"], 778)
        self.assertEqual(m["2"]["all"]["branch"]["cost"]["shared"], [100, 63484])
        self.assertEqual(m["2"]["all"]["direct4"]["cost"]["shared"], [250, 101626])
        for late in ("0", "2"):
            for panel in ("all", "holdout", "dec"):
                scores = m[late][panel]
                for row in scores.values():
                    self.assertEqual(
                        row["found"],
                        scores["direct"]["found"] + row["gained"] - row["lost"],
                    )
                    self.assertLessEqual(row["first"], row["found"])
                    self.assertLessEqual(row["found"], row["available"])
                    self.assertEqual(
                        row["cost"]["shared"][0],
                        row["shared_detail_calls"] + row["shared_list_calls"],
                    )
                    self.assertEqual(
                        row["cost"]["separate"][0],
                        row["detail_calls"] + row["list_calls"],
                    )
                for left, right in (("id", "shard"), ("retry_id", "retry_shard")):
                    for key in ("first", "found", "detail_calls", "list_calls"):
                        self.assertEqual(scores[left][key], scores[right][key])

    def test_invalid_trace(self):
        with self.assertRaises(ValueError):
            r.play([0, 1], "34", 0, "id")
        with self.assertRaises(ValueError):
            r.costs({(3, 4): 1}, 2)

    def test_compare_prior_replay_and_clock(self):
        earlier = r.h.verify()["metrics"]["dense"]["policies"]
        data = json.loads(r.OUT.read_bytes())
        for before, now, delay in (
            ("initial", "direct", "0"),
            ("id", "id", "0"),
            ("defer4", "wait4", "0"),
            ("delay2branch", "branch", "2"),
            ("delay2id", "id", "2"),
        ):
            row = data["metrics"][delay]["all"][now]
            self.assertEqual(row["found"], earlier[before]["found"])
            self.assertEqual(row["detail_calls"], earlier[before]["reads"])
        # Versions 750 and 751 share a date. A day-based retry must skip 751.
        december = r.inputs(data["dec"], r.h.archive.VERSIONS, 0)
        self.assertEqual(r.score(*december, 0, "direct", wait=1)["found"], 687)
