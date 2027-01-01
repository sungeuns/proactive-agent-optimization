"""Separate presentation from past observations and from actual browser state."""

import copy
import itertools
import json
import unittest

from optional import catch_renew_notice as exp


class Issuance(unittest.TestCase):
    def test_exhaustive_reappearance_with_price_changes_and_gaps(self):
        for tail in itertools.product((0, -5, -10, 4, 6, 9), repeat=5):
            values = (7,) + tail
            valid = all(values)
            last = max((i for i, v in enumerate(values) if v < 0), default=0)
            target = bool(
                valid
                and last
                and 0 < values[-1] <= 7
                and values[-1] < abs(values[last])
            )
            self.assertEqual(exp.oracle(values), target)
            row = exp.watch(1, values)
            if valid:
                self.assertEqual(exp.choose([row], "history"), [1] if target else [])
                self.assertEqual(
                    exp.choose([row], "price"), [1] if 0 < values[-1] <= 7 else []
                )
            else:
                self.assertIsNone(row)

    def test_equal_current_information_with_different_truth(self):
        a = [exp.watch(1, [8, -10, 8]), exp.watch(2, [8, 8, 8])]
        b = [exp.watch(1, [8, 8, 8]), exp.watch(2, [8, -10, 8])]
        self.assertEqual(exp.choose(a, "price"), exp.choose(b, "price"))
        self.assertEqual(exp.choose(a, "drop"), [])
        self.assertEqual(exp.choose(a, "history"), [1])
        self.assertEqual(exp.choose(b, "history"), [2])

    def test_rank_and_coverage(self):
        cards = [
            exp.watch(1, [8, 7, 5]),
            exp.watch(2, [8, -9, 8]),
            exp.watch(3, [8, -12, 7]),
            exp.watch(4, [8, -9, 9]),
        ]
        self.assertEqual(exp.choose(cards, "price"), [1, 3, 2])
        self.assertEqual(exp.choose(cards, "history"), [3, 2])
        self.assertEqual(exp.choose(cards, "middle"), [3, 2])

    def test_input_gaps_and_no_denominator(self):
        window, batches = exp.audit_panel([{"x": 4}, {"x": -8}, {}, {"x": 3}], 3)
        self.assertEqual(window["totals"]["empty"], 1)
        self.assertEqual(window["totals"]["lists"], 0)
        self.assertFalse(batches)


class Registry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(exp.OUT.read_bytes())
        cls.scores = exp.verify()

    def test_primary_failure_and_secondary_replay(self):
        self.assertEqual(self.scores["schedule"]["14"]["denominators"]["lists"], 0)
        self.assertEqual(self.scores["schedule"]["7"]["arms"]["html"]["outside"], 32)
        observed = self.scores["supplement"]["7"]
        self.assertEqual(observed["denominators"]["eligible"], 1488)
        self.assertEqual(observed["denominators"]["target_lists"], 414)
        self.assertEqual(observed["arms"]["html"]["hit"], 392)
        self.assertEqual(observed["arms"]["past_html"]["hit"], 414)
        self.assertEqual(observed["arms"]["html"]["outside"], 29)
        self.assertEqual(observed["arms"]["past_html"]["outside"], 0)

    def test_no_format_lift_and_no_omitted_batches(self):
        for group in self.scores.values():
            for window in group.values():
                arms = window["arms"]
                self.assertEqual(arms["html"], arms["json"])
                self.assertEqual(arms["past_html"], arms["past_json"])
        logs = self.doc["browser"]["records"]
        self.assertEqual(len(logs), 73)
        self.assertEqual(sum(r["requested"] for r in logs), 4242)
        for row in logs:
            self.assertEqual(row["receipts"], row["picks"])
            self.assertEqual(row["immediate"], row["requested"])
            self.assertLess(row["checked"], row["deadline"])
        bad = copy.deepcopy(self.doc)
        bad["browser"]["records"].pop()
        with self.assertRaises(ValueError):
            exp.summary(bad)

    def test_timeout_is_not_a_success_or_evidence_of_silence(self):
        record = copy.deepcopy(self.doc["browser"]["records"][0])
        record["checked"] = record["deadline"]
        self.assertTrue(
            all(x is None for x in exp.grade_record(record, 0, record["picks"]))
        )
        doc = copy.deepcopy(self.doc)
        doc["browser"]["records"][0] = record
        scores = exp.summary(doc)["schedule"]["7"]["arms"]["past_html"]
        self.assertEqual((scores["quiet"], scores["unknown"]), (16, 16))
        record["windows"] = 1
        with self.assertRaises(ValueError):
            exp.grade_record(record, 0, record["picks"])

    def test_reject_another_item_and_preexpiry_rollback(self):
        for change in ("sku", "clock", "read", "left"):
            record = copy.deepcopy(self.doc["browser"]["records"][0])
            if change == "sku":
                record["receipts"][0] = 101
            if change == "clock":
                record["deadline"] += 1
            if change == "read":
                record["gets"].reverse()
            if change == "left":
                record["left"] = 1
            with self.assertRaises(ValueError):
                exp.grade_record(record, 0, record["picks"])

    def test_negative_controls(self):
        controls = self.doc["browser"]["controls"]
        self.assertEqual(controls["fare"]["calls"], 4)
        self.assertEqual(controls["denied"]["permission"], "denied")
        for c in controls.values():
            self.assertEqual(c["receipts"], [0] * 4)
            self.assertEqual(c["requested"], 0)


class Gaps(unittest.TestCase):
    def test_absent_prices_are_not_filled_forward(self):
        from optional import catch_renew_notice_gaps as g
        from optional import catch_renew_notice_retest as follow

        for path, label in (
            ((7, -10, 0, 7), "missing_proof"),
            ((7, 0, -10, 7), "eligible"),
            ((7, 0, -6, 7), "outside_proof"),
            ((7, 0, 5, 0), "missing_end"),
            ((7, -10, 0, 8), "outside_price"),
            ((7, 7, 7, 7), "outside_proof"),
        ):
            self.assertEqual(g.classify(path), label)
            row = follow.recover(1, path)
            self.assertEqual(row is None, label.startswith("missing"))
            if row:
                self.assertEqual(
                    bool(exp.choose([row + [0]], "history")), label == "eligible"
                )
        self.assertEqual(follow.recover(1, (7, -10, 0, 8))[3:], [0, 0])

    def test_exhaustive_completions(self):
        from optional import catch_renew_notice_gaps as g

        for tail in itertools.product((0, -5, -10, 4, 7, 9), repeat=4):
            path = (7,) + tail
            outcomes = set()
            for values in itertools.product(
                *[(-10, -2, 4, 9) if v == 0 else (v,) for v in path]
            ):
                outcomes.add(exp.oracle(values))
            status = g.classify(path)
            if not status.startswith("missing"):
                self.assertEqual(outcomes, {status == "eligible"})

    def test_post_gap_lists_stay_distinct(self):
        from optional import catch_renew_notice_retest as follow

        result = follow.verify()
        self.assertEqual(
            (result["targets"], result["recovered"], result["eligible"]),
            (425, 11, 2148),
        )
        self.assertEqual(result["arms"]["past_html"], result["arms"]["past_json"])
        self.assertEqual(
            result["arms"]["past_json"],
            {
                "kept": 414,
                "hit": 425,
                "wrong": 0,
                "new": 11,
                "changed": 116,
                "quiet": 7,
            },
        )
