"""Test the measurement and decision boundaries without installing a local model."""

import json
import unittest
from collections import Counter
from unittest.mock import patch

from optional import agent_run, intent


class IntentRuns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [
            json.loads(s) for s in intent.SOURCE.read_text(encoding="utf8").splitlines()
        ]

    def test_frozen_inputs_balanced(self):
        self.assertEqual(len(self.rows), 72)
        self.assertEqual(len({r["message"] for r in self.rows}), 72)
        self.assertEqual(len({r["id"] for r in self.rows}), 72)
        self.assertEqual(
            Counter((r["lang"], r["expected"]) for r in self.rows),
            {(l, k): 9 for l in ("ko", "en") for k in intent.LABELS},
        )

    def test_no_answer_or_identifiers_in_prompt(self):
        row = self.rows[0]
        with patch.object(
            intent, "infer", return_value=("QUIET", "stop", "version")
        ) as inference:
            for p in intent.PROMPTS.values():
                intent.route(row["message"], p, next(iter(intent.MODELS)))
                messages = inference.call_args.args[2]
                self.assertEqual(
                    messages,
                    [
                        {"role": "system", "content": p},
                        {"role": "user", "content": row["message"]},
                    ],
                )

    def test_invalid_output_fails_closed(self):
        with (
            patch.object(intent, "infer", return_value=("WATCH", "length", "v")),
            self.assertRaises(ValueError),
        ):
            intent.route("sample", "p", next(iter(intent.MODELS)))
        for bad in (["UNDECIDED"], [], ["WATCH", "ASK"]):
            with self.assertRaises(ValueError):
                intent.score(self.rows[:1], bad)

    def test_recompute_every_recorded_score(self):
        for name in intent.MODELS:
            run = json.loads(
                (intent.ROOT / "results" / f"intent-{name}.json").read_text(
                    encoding="utf8"
                )
            )
            self.assertEqual(run["model"], name)
            for k, v in intent.fingerprint().items():
                self.assertEqual(run[k], v)
            self.assertEqual(run["ids"], [r["id"] for r in self.rows])
            self.assertEqual(set(run["labels"]), set(intent.PROMPTS))
            self.assertEqual(run["metrics"], intent.summarize(self.rows, run["labels"]))
            self.assertEqual(sum(run["metrics"]["paired"].values()), 72)

    def test_asymmetric_error_costs(self):
        data = [{"expected": k} for k in intent.LABELS]
        r = intent.score(data, ["WATCH", "WATCH", "WATCH", "QUIET"])
        self.assertEqual((r["correct"], r["false_watch"], r["missed_stop"]), (2, 2, 1))

    def test_drafts_cannot_change_price_or_add_actions(self):
        good = "Q 650000 KRW"
        self.assertEqual(agent_run.exact_or_template(650000, good), (good, True))
        for draft in (
            "Q 65 KRW",
            good + " buy it",
            "",
            None,
            "Q 650000 USD",
            good + "\nmore",
        ):
            self.assertEqual(agent_run.exact_or_template(650000, draft), (good, False))
        for price in (True, 0, -1, "650000"):
            with self.assertRaises(ValueError):
                agent_run.exact_or_template(price, good)

    def test_gateway_audit(self):
        for name in intent.MODELS:
            for prefix in ("gateway", "gateway-repeat"):
                with self.subTest(model=name, prefix=prefix):
                    self.check_gateway_report(prefix, name)

    def check_gateway_report(self, prefix, name):
        report = json.loads(
            (intent.ROOT / "results" / f"{prefix}-{name}.json").read_text()
        )
        self.assertEqual(report["model"], name)
        self.assertIs(report["delivery_enabled"], False)
        self.assertIs(report["synthetic"], True)
        self.assertEqual(
            [r["case"] for r in report["cases"]], [k for k, _ in agent_run.CASES]
        )
        exact = 0
        for case in report["cases"]:
            expected = case["case"] in {"price", "restock", "last_won", "rebound"}
            self.assertEqual(case["gateway_posts"], 2 * int(expected))
            self.assertEqual(case["completed_runs"], int(expected))
            self.assertEqual(case["replay_same_run"], True if expected else None)
            self.assertEqual(len(case["generations"]), int(expected))
            self.assertEqual(
                case["local_receipts"],
                int(expected or case["case"] in {"cancel_after", "changed"}),
            )
            for generation in case["generations"]:
                self.assertEqual(
                    generation["total"], dict(agent_run.CASES)[case["case"]]
                )
                self.assertTrue(generation["verified_message"])
                self.assertFalse(
                    generation["tools"] or generation["ceiling_digits_present"]
                )
                self.assertIs(type(generation["format_only_exact"]), bool)
                if generation["exact"]:
                    self.assertTrue(generation["price_found"])
                    exact += 1
        self.assertEqual(report["raw_exact"], exact)
        self.assertEqual(report["canonical_fallbacks"], 4 - exact)
