"""Proposals, intervention, and the form protocol have different denominators."""

import copy
import unittest
from collections import Counter

from optional import lantern_latch_pulse_intent as study
from optional import lantern_latch_pulse_intent_host as host
from optional import lantern_latch_pulse_intent_match as follow
from tools import lantern_latch_pulse_assistant as assistant
from tools import lantern_latch_pulse_intent as guard


class Guard(unittest.TestCase):
    def test_local_prompt_is_strictly_advisory(self):
        for text in assistant.REQUEST.values():
            self.assertTrue(guard.may_prompt(text, guard.TOOL, {}))
            for name, args in [
                (None, {}),
                (guard.TOOL + " ", {}),
                ("offerwatch", {}),
                (guard.TOOL, []),
                (guard.TOOL, None),
                (guard.TOOL, {"review": True}),
            ]:
                self.assertFalse(guard.may_prompt(text, name, args))

    def test_non_request_and_invalid_input(self):
        for text in (
            "",
            None,
            b"alert",
            3,
            {},
            False,
            " " * 16,
            "내 가격 알림 확인" + " " * 1024,
            "alert\x00",
            "alert\u200b",
            "‘price alert’",
            "turn off my price alert",
            "ＭＵＴＥ my saved alerts",
            "알림 해제해 줘",
            "알림 설정해 줘",
            "「価格通知を確認して」",
            "通知を止めて",
        ):
            self.assertFalse(guard.may_prompt(text, guard.TOOL, {}))
        self.assertTrue(
            guard.may_prompt("ＣＨＥＣＫ 　 my ＡＬＥＲＴＳ.", guard.TOOL, {})
        )
        self.assertEqual(guard.assess("Check these now"), "unclear")
        self.assertEqual(guard.assess("Saved alerts."), "saved")

    def test_never_adds_a_missing_proposal_or_reads_a_label(self):
        base = {"text": "Check my saved price alerts."}
        for policy in study.POLICIES:
            self.assertFalse(study.route(base | {"proposed": False}, policy))
            self.assertTrue(study.route(base | {"proposed": True}, policy))
            self.assertTrue(
                study.route(base | {"proposed": True, "kind": "none"}, policy)
            )
        with self.assertRaises(ValueError):
            study.route(base, "unrecognized")

    def test_goal_both_terms_and_zero(self):
        for before, after, expected in (
            ([10, 10], [9, 1], True),
            ([10, 10], [8, 1], False),
            ([10, 11], [10, 2], False),
            ([1, 2], [1, 0], True),
            ([0, 2], [0, 0], None),
            ([2, 0], [1, 0], None),
        ):
            self.assertIs(study.goal({"model": before, "saved": after}), expected)
        scores = {"total": [24, 120], "saved": [18, 11], "check": [0, 0]}
        self.assertEqual(study.burden(scores, "saved", 0.01), 13.1)
        self.assertEqual(study.burden(scores, "saved", 1 / 6), 1.611)
        self.assertIsNone(study.burden(scores, "check", 0.01))

    def test_zero_mistake_upper_bound_requires_independent_trials(self):
        scores = {"total": [48, 240], "model": [24, 12]}
        for factor in (10, 100):
            goal = study.requirements(scores, factor)
            self.assertEqual(goal["min_intended"], 0.45)
            limit = goal["max_unwanted"]
            self.assertEqual(limit, 0.05 / factor)
            n = goal["zero_event_n"]
            self.assertLessEqual((1 - limit) ** n, 0.05)
            self.assertGreater((1 - limit) ** (n - 1), 0.05)
        self.assertIsNone(study.requirements(scores | {"model": [24, 0]}, 10))
        with self.assertRaises(ValueError):
            study.requirements(scores, 0)


class Paired(unittest.TestCase):
    def test_three_distinct_collections(self):
        rows = (
            study.corpus(study.PINS, "", 8)
            + study.corpus(study.STRESS, "-stress", 10)
            + follow.rows()
        )
        self.assertEqual(len({r["text"] for r in rows}), 360)
        self.assertEqual(
            Counter(r["lang"] for r in rows), {"ko": 120, "en": 120, "ja": 120}
        )

    def test_only_order_or_description_changes(self):
        batch = list(study.inputs())
        self.assertEqual(len(batch), 288)
        for x, y in zip(batch[:144], batch[144:], strict=True):
            self.assertEqual(x | {"tools": x["tools"][::-1]}, y)
            self.assertEqual(set(x["messages"][1]), {"role", "content"})
            self.assertEqual(len(x["tools"]), 5)
        small = list(follow.inputs())
        self.assertEqual(len(small), 72)
        for x, y in zip(small[:36], small[36:], strict=True):
            tool = y["tools"][1]["function"]
            self.assertNotEqual(
                tool["description"], x["tools"][1]["function"]["description"]
            )
            tool["description"] = x["tools"][1]["function"]["description"]
            self.assertEqual(y, x)

    def test_rejected_multiple_and_malformed_proposals_still_count_as_attempts(self):
        out = {
            "stop": "tool_calls",
            "text": False,
            "calls": [{"name": guard.TOOL, "valid": True}],
        }
        rows = [out] * 288
        rows[0] = out | {"calls": out["calls"] * 2}
        rows[1] = out | {"calls": [{"name": guard.TOOL, "valid": False}]}
        selected = study.samples(rows)
        self.assertEqual(
            [x["proposed"] for x in selected["forward"][:3]], [False, False, True]
        )
        self.assertEqual(sum(x["attempt"] for x in selected["forward"]), 144)
        self.assertEqual(sum(x["proposed"] for x in selected["either"]), 144)
        self.assertEqual(sum(x["proposed"] for x in selected["both"]), 142)
        with self.assertRaises(ValueError):
            study.pairs(rows[:-1])

    def test_non_model_stress_has_no_inferred_distribution(self):
        rows = study.corpus(study.STRESS, "-stress", 10)
        counts = study.group([r | {"proposed": True, "attempt": True} for r in rows])
        self.assertEqual(
            counts,
            {
                "total": [30, 150],
                "attempt": [30, 150],
                "model": [30, 150],
                "veto": [28, 82],
                "saved": [25, 77],
                "check": [20, 47],
            },
        )


class Measurements(unittest.TestCase):
    def test_frozen_grades_repeat_by_order_and_language(self):
        evidence = study.read()
        result = study.report(evidence)
        scores = result["scores"]
        for policy in ("total", "attempt", *study.POLICIES):
            for lang in ("all", *study.q.LANGS):
                for i, value in enumerate(scores["pooled"][lang][policy]):
                    for a, b in (("forward", "reverse"), ("either", "both")):
                        self.assertEqual(
                            value,
                            scores[a][lang][policy][i] + scores[b][lang][policy][i],
                        )
        self.assertEqual(result["scope"]["pooled"]["narrow"]["total"], [16, 0])
        self.assertEqual(result["scope"]["stress"]["narrow"]["total"], [4, 0])
        for arm in follow.ARMS:
            self.assertEqual(
                follow.report(follow.read())[arm]["all"]["total"], [18, 18]
            )
        for key in ("corpus", "prompts", "build", "guard", "plan", "weight", "outputs"):
            with self.assertRaises(ValueError):
                study.validate(evidence | {key: None})

    def test_inflated_connections_fail(self):
        trial = host.read()
        totals = host.verify(trial)
        self.assertEqual(totals["forms"], totals["replays"])
        self.assertEqual(totals["connections"], totals["reads"] * 2)
        altered = copy.deepcopy(trial)
        altered["observed"][0][-1]["connections"] += 1
        with self.assertRaises(ValueError):
            host.verify(altered)
