"""No desktop needed. Test discontinuities and reconstruct frame intervals."""

import json
import unittest

from optional import notice_screen as n


class Policy(unittest.TestCase):
    def test_notice_is_not_known_before_arrival(self):
        for arm in ("now", "g5", "g15", "g40"):
            self.assertIsNone(n.due("lead3", arm, 296999))
            self.assertEqual(n.due("lead3", arm, 297000), "notice")
        self.assertIsNone(n.due("lead180", "post", 299999))
        self.assertEqual(n.due("lead180", "post", 300000), "actual")
        self.assertIsNone(n.due("lead180", "post60", 359999))
        self.assertEqual(n.due("lead180", "post60", 360000), "actual")

    def test_latest_visible_revision_changes_the_requested_time(self):
        for name, at in [
            ("lead180", 285),
            ("advance", 220),
            ("extend", 405),
            ("missed", 285),
        ]:
            self.assertIsNone(n.due(name, "g15", at * 1000 - 1))
            self.assertEqual(n.due(name, "g15", at * 1000), "notice")
        self.assertIsNone(n.due("cancel8", "g5", 295000))
        self.assertEqual(n.due("cancel8", "g15", 285000), "notice")
        self.assertIsNone(n.due("cancel8", "g15", 292000))
        self.assertEqual(n.due("cancel8", "g15", 540000), "ordinary")

    def test_stall_blocks_processing_not_clock(self):
        self.assertEqual(n.due("stall", "g15", 287999), "notice")
        for arm in n.ARMS:
            self.assertIsNone(n.due("stall", arm, 288000))
            self.assertIsNone(n.due("stall", arm, 316999))
        self.assertEqual(n.due("stall", "post", 317000), "actual")
        self.assertIsNone(n.due("stall", "post60", 317000))

    def test_censoring_and_stale_duration_intervals(self):
        self.assertEqual(
            n.bounds(300000, 303210, 300),
            {"loss": [0, 0], "stale": [0, 3210], "status": "late"},
        )
        self.assertEqual(
            n.bounds(299123, 300012, 300),
            {"loss": [0, 877], "stale": [0, 12], "status": "uncertain"},
        )
        self.assertEqual(
            n.bounds(210000, 245000, None),
            {"loss": [295000, 330000], "stale": [0, 0], "status": "unchanged"},
        )
        self.assertEqual(n.bounds(298000, 300000, 300)["status"], "uncertain")
        self.assertEqual(n.bounds(298000, 299999, 300)["status"], "clear")
        with self.assertRaises(ValueError):
            n.bounds(100, 99, 300)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads(n.OUT.read_text())

    def test_all_arms_and_each_transition_recounted(self):
        result = n.verify(self.source)
        self.assertEqual(set(result), set(n.ARMS))
        for records in result.values():
            self.assertEqual(len(records), len(n.CASES) * 6)
        for block in self.source["blocks"]:
            case = block["case"]
            actual = n.CASES[case][0]
            for r in block["rows"]:
                x = n.inspect(case, r)
                times = r["frames"]
                transitions = dict(r["states"])
                state = None
                exact = []
                blank = []
                for i, (left, duration) in enumerate(times):
                    state = transitions.get(i, state)
                    if state == "exact":
                        exact.append(left)
                    if state == "blank":
                        blank.append(left + duration)
                if len(transitions) > 2:
                    self.assertEqual(x["status"], "unresolved")
                elif actual is not None:
                    if max(exact) >= 1000 * actual:
                        self.assertEqual(x["status"], "late")
                    elif min(blank) < 1000 * actual:
                        self.assertEqual(x["status"], "clear")
                    else:
                        self.assertEqual(x["status"], "uncertain")
                    self.assertEqual(x["stale"][0], max(0, max(exact) - 1000 * actual))
                    self.assertEqual(x["loss"][0], max(0, 1000 * actual - min(blank)))

    def test_bad_trace_and_false_policy_labels_rejected(self):
        with self.assertRaises(ValueError):
            n.verify(self.source | {"blocks": self.source["blocks"][:-1]})
        block = self.source["blocks"][0]
        r = block["rows"][0]
        for changed in (
            {"last_poll": r["closed"][0] + 1},
            {"closed": [*r["closed"][:3], "ordinary"]},
            {"states": [[0, "blank"]]},
            {"frames": r["frames"][:2]},
        ):
            with self.assertRaises(ValueError):
                n.inspect(block["case"], r | changed)


class Solo(unittest.TestCase):
    def test_archived_order_and_close_clock(self):
        from optional import notice_screen_solo as solo

        data = json.loads(solo.OUT.read_text())
        answers = solo.verify(data)
        self.assertEqual(len(answers), 7)
        self.assertTrue(all(len(arr) == 14 for arr in answers.values()))
        row = data["runs"][0]
        for patch in (
            {"lead": 5},
            {"closed": [0, 1]},
            {"previous": 100000},
            {"states": [[0, "blank"]]},
        ):
            with self.assertRaises(ValueError):
                solo.verify(data | {"runs": [row | patch, *data["runs"][1:]]})
