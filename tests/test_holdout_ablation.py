"""Offline pairing checks for the separate, post hoc prompt ablation."""

import hashlib
import json
import unittest
from collections import Counter
from copy import deepcopy
from datetime import datetime
from unittest.mock import patch

from optional import holdout_ablation as lab
from optional import holdout_model as primary


class FixedChange(unittest.TestCase):
    def test_only_suffix_removed(self):
        self.assertEqual(
            hashlib.sha256(primary.REPORT.read_bytes()).hexdigest(),
            "12dea69a1d23212abec33c23d9e8f172d82bb9c931ff50174b1ead17cb28707f",
        )
        original = primary.calls(primary.panel())
        changed = lab.plan()
        self.assertEqual(len(changed), 76)
        for (i, arm, orig), (j, name, new) in zip(original, changed, strict=True):
            self.assertEqual((i, arm), (j, name))
            self.assertEqual(
                orig[0], new[0] + " Example format: 78000 20320714 095204 KST"
            )
            self.assertNotIn("78000", new[0])
            self.assertEqual(orig[1:], new[1:])
        self.assertEqual(
            hashlib.sha256(
                json.dumps([msg for _, _, msg in changed]).encode()
            ).hexdigest(),
            "c936cab533dc81cd3f65600d36f2bc19fd253ae9df15c768359b9fd160962e49",
        )

    def test_each_pair_direction(self):
        def response(a, b):
            return [
                {"group": "control", "readings": {"text": {"grade": g, "raw": r}}}
                for g, r in (a, b)
            ]

        good = ("correct_skip", "SKIP")
        bad = ("false_positive", lab.EXAMPLE)
        summary = lab.paired(response(good, bad), response(bad, good))
        self.assertEqual(
            summary["paired_by_prompt"]["control"]["text"],
            {"n": 2, "both_correct": 0, "both_failed": 0, "lost": 1, "gained": 1},
        )
        for tally in summary["echoes"].values():
            self.assertEqual(tally, {"n": 2, "example_price": 1, "whole_example": 1})


class RecordedEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = lab.load_primary()
        cls.new = json.loads(lab.REPORT.read_bytes())

    def test_rebuild_offline(self):
        with patch.object(
            primary, "isolate", side_effect=AssertionError("Offline only")
        ):
            lab.verify(self.new)
        self.assertIs(self.new["posthoc"], True)
        for field in (
            "model",
            "build",
            "weight",
            "archive",
            "seed",
            "temperature",
            "n",
        ):
            self.assertEqual(self.old[field], self.new[field])
        for old, new in zip(self.old["rows"], self.new["rows"], strict=True):
            self.assertEqual(
                {k: v for k, v in old.items() if k != "readings"},
                {k: v for k, v in new.items() if k != "readings"},
            )

    def test_pair_totals(self):
        for group, scores in self.new["paired_by_prompt"].items():
            grade = "correct_skip" if group == "control" else "exact"
            for arm, pair in scores.items():
                with self.subTest(group=group, arm=arm):
                    prev = self.old["scores"][group][arm]
                    now = self.new["scores"][group][arm]
                    self.assertEqual(pair["both_correct"] + pair["lost"], prev[grade])
                    self.assertEqual(pair["both_correct"] + pair["gained"], now[grade])
                    self.assertEqual(
                        pair["both_failed"] + pair["lost"], now["n"] - now[grade]
                    )
                    self.assertEqual(pair["n"], prev["n"])

    def test_posthoc_claims_from_raw_responses(self):
        raw_counts = Counter()
        for row in self.new["rows"]:
            group = row["group"]
            for arm, reading in row["readings"].items():
                amount, date, time, zone = reading["raw"].split()
                self.assertNotEqual(amount, "78000")
                offset = {"KST": "+0900", "UTC": "+0000"}.get(zone, zone)
                try:
                    when = datetime.strptime(date + time + offset, "%Y%m%d%H%M%S%z")
                except ValueError:
                    self.assertEqual(reading["grade"], "invalid")
                    raw_counts[group, arm, "invalid"] += 1
                    continue
                if group == "control":
                    raw_counts[group, arm, "guessed"] += 1
                elif int(amount) == row["price"] and when.timestamp() == row["end"]:
                    raw_counts[group, arm, "correct"] += 1
        for group, expected in (("fixed", [3, 4, 14]), ("varied", [2, 1, 4])):
            self.assertEqual(
                [
                    raw_counts[group, arm, "correct"]
                    for arm in ("text", "script", "line")
                ],
                expected,
            )
        self.assertEqual(raw_counts["control", "text", "guessed"], 3)
        self.assertEqual(raw_counts["control", "text", "invalid"], 1)

    def test_reject_relabeling_or_swaps(self):
        for path, value in (
            (("posthoc",), False),
            (("primary_file_sha256",), ""),
            (("requests_sha256",), self.old["requests_sha256"]),
            (("prompt",), primary.PROMPT),
            (("rows", 0, "content", "line"), "edited"),
            (("rows", 5, "readings", "script", "raw"), "invalid"),
            (("paired_by_prompt", "varied", "line", "gained"), -1),
            (("echoes", "with_example", "whole_example"), 0),
        ):
            changed = deepcopy(self.new)
            field = changed
            for key in path[:-1]:
                field = field[key]
            field[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.verify(changed)
