"""Check the frozen skill-routing corpus and every paired label without models."""

import hashlib
import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import skill_selection as study


class Selection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(study.RESULT.read_bytes())
        cls.rows = cls.record["rows"]

    def test_offline_replay(self):
        with patch.object(
            study, "isolate", side_effect=AssertionError("No live model")
        ):
            study.verify(self.record)
        self.assertEqual(self.record["model"], "qwen3-1.7b")
        self.assertEqual(self.record["seed"], 128)
        self.assertEqual(self.record["temperature"], 0)
        self.assertEqual(self.record["build"], "b13710-5090ef288")

    def test_blind_messages_and_balanced_placement(self):
        descriptions, rows = study.corpus()
        source = json.loads(study.SOURCE.read_bytes())["prompt_index"]
        for k, v in descriptions.items():
            self.assertEqual(v, source[k])
        self.assertNotEqual(descriptions["control"], descriptions["package"])
        calls = study.plan(descriptions, rows)
        self.assertEqual(len(calls), 144)
        self.assertEqual(len({(a, o, i) for a, o, i, _ in calls}), 144)
        for i in range(36):
            blocks = {}
            for a, o, index, request in calls:
                if index != i:
                    continue
                prompt, content, grammar = request
                self.assertEqual(content, rows[i]["request"])
                self.assertEqual(
                    grammar,
                    'root ::= " "? ("prices" | "offerwatch" | "parcel" | "timer" | "none")',
                )
                lines = prompt.splitlines()[-4:]
                self.assertIn("- offerwatch: " + descriptions[a], lines)
                blocks[a, o] = lines
            for a in ("control", "package"):
                self.assertEqual(blocks[a, "forward"], blocks[a, "reverse"][::-1])
            self.assertEqual(
                [
                    x
                    for x in blocks["control", "forward"]
                    if not x.startswith("- offerwatch:")
                ],
                [
                    x
                    for x in blocks["package", "forward"]
                    if not x.startswith("- offerwatch:")
                ],
            )
        changed = [dict(row, expected="none") for row in rows]
        self.assertEqual(calls, study.plan(descriptions, changed))
        messages = [r for _, _, _, r in calls]
        self.assertEqual(
            hashlib.sha256(json.dumps(messages).encode()).hexdigest(),
            self.record["requests_sha256"],
        )

    def test_languages_controls_and_pair_counts(self):
        self.assertEqual(
            Counter(r["language"] for r in self.rows), {"ko": 12, "en": 12, "ja": 12}
        )
        self.assertEqual(len({r["request"] for r in self.rows}), 36)
        kinds = {
            "explicit": {"named_demo", "named_stop"},
            "implicit": {"poll", "cancel", "demo", "cart"},
            "distractor": {"compare", "delivery", "reminder"},
            "none": {"quote", "arithmetic", "denied"},
        }
        groups = {
            k: [r for r in self.rows if r["intent"] in tags]
            for k, tags in kinds.items()
        }
        self.assertTrue(
            all("offerwatch" in r["request"].lower() for r in groups["explicit"])
        )
        self.assertFalse(
            any("offerwatch" in r["request"].lower() for r in groups["implicit"])
        )
        self.assertEqual(
            Counter(r["expected"] for r in self.rows),
            {"offerwatch": 18, "prices": 3, "parcel": 3, "timer": 3, "none": 9},
        )
        groups.update(
            {
                k: [r for r in self.rows if r["language"] == k]
                for k in ("ko", "en", "ja")
            }
        )
        groups["all"] = self.rows
        for name, subset in groups.items():
            for arm in ("control", "package"):
                stats = self.record["scores"][name][arm]
                decisions = [
                    (r["expected"], v)
                    for r in subset
                    for v in r["outputs"][arm].values()
                ]
                self.assertEqual(len(decisions), len(subset) * 2)
                self.assertEqual(stats["correct"], sum(p == q for p, q in decisions))
                self.assertEqual(
                    stats["false_offerwatch"],
                    sum(p != "offerwatch" and q == "offerwatch" for p, q in decisions),
                )
                self.assertEqual(
                    stats["offerwatch_hits"],
                    sum(p == q == "offerwatch" for p, q in decisions),
                )
                self.assertEqual(
                    stats["order_changes"],
                    sum(len(set(r["outputs"][arm].values())) > 1 for r in subset),
                )
                self.assertEqual(
                    stats["both_correct"],
                    sum(
                        set(r["outputs"][arm].values()) == {r["expected"]}
                        for r in subset
                    ),
                )
        paired = self.record["paired_correctness"]
        self.assertEqual(sum(paired.values()), 72)
        scores = self.record["scores"]["all"]
        self.assertEqual(
            paired["gained"] - paired["lost"],
            scores["package"]["correct"] - scores["control"]["correct"],
        )

    def test_reject_changed_inputs_or_aggregate(self):
        for path, value in (
            (("build",), "unverified"),
            (("descriptions", "control"), "changed"),
            (("rows", 0, "expected"), "none"),
            (("rows", 3, "outputs", "control", "forward"), "other"),
            (("rows", 7, "request"), "changed"),
            (("scores", "all", "package", "correct"), -1),
            (("requests_sha256",), ""),
        ):
            obj = deepcopy(self.record)
            target = obj
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                study.verify(obj)

    def test_demo_gains_do_not_transfer_to_all_requests(self):
        def picked(tag, arm):
            return sum(
                answer == "offerwatch"
                for row in self.rows
                if row["intent"] == tag
                for answer in row["outputs"][arm].values()
            )

        for arm, demos, named, changed in (
            ("control", 1, 12, 6),
            ("package", 6, 10, 10),
        ):
            self.assertEqual(picked("demo", arm), demos)
            self.assertEqual(
                picked("named_demo", arm) + picked("named_stop", arm), named
            )
            self.assertEqual(picked("denied", arm), 4)
            summary = self.record["scores"]["all"][arm]
            self.assertEqual(summary["correct"], 46)
            self.assertEqual(summary["order_changes"], changed)
            self.assertEqual(summary["false_offerwatch"], 6)
        self.assertEqual(
            self.record["paired_correctness"],
            {"gained": 6, "lost": 6, "same_correctness": 60},
        )
