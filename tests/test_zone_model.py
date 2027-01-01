"""No inference service needed to reproduce the scored shipping predictions."""

import itertools
import json
import unittest
from unittest.mock import patch

from optional import zone_model as lab


class ZoneModelTests(unittest.TestCase):
    def test_balanced_pairs(self):
        docs = dict(lab.cases())
        self.assertEqual(len(docs), 80)
        self.assertEqual(len(set(docs.values())), 80)
        for style, order, kr, jp in itertools.product(
            ("ko", "ko_alt", "en", "en_alt"), ("KR", "JP"), (0, 1), (0, 1)
        ):
            suffix = f"{style}-{order}-{kr}{jp}"
            plain, typed = docs[f"html/{suffix}"], docs[f"typed/{suffix}"]
            start = typed.index(lab.page.START)
            end = typed.index(lab.page.END) + len(lab.page.END) + 1
            self.assertEqual(typed[:start] + typed[end:], plain)
            self.assertTrue(plain.split("<p>", 1)[1].startswith(order))
            self.assertEqual(plain.count("<p>"), 2)
            self.assertEqual(lab.visible(plain), "BEFORE" if kr else "AFTER")
            self.assertEqual(lab.guarded(typed), lab.visible(plain))
            record = lab.page.block(typed)
            self.assertEqual(
                record["zones"],
                {
                    "KR": {"minimum": 100000, "fee": 15000, "before_coupon": bool(kr)},
                    "JP": {"minimum": 100000, "fee": 15000, "before_coupon": bool(jp)},
                },
            )

    def test_conflicting_and_missing_controls(self):
        for key, doc in lab.cases():
            if key.startswith("conflict/"):
                self.assertEqual(
                    {lab.visible(doc), lab.machine(doc)}, {"BEFORE", "AFTER"}
                )
                self.assertEqual(lab.guarded(doc), "SKIP")
            elif key.startswith("missing/"):
                self.assertNotIn("<p>KR", doc)
                self.assertNotIn('"KR":', doc)
                self.assertEqual(lab.guarded(doc), "SKIP")

    def test_blind_input_and_rejected_answers(self):
        model = "qwen3-1.7b"
        html = next(lab.cases())[1]
        with patch.object(lab, "infer", return_value=("SKIP", "stop", "test")) as infer:
            self.assertEqual(lab.extract(model, html), ("SKIP", "test"))
            self.assertEqual(
                infer.call_args.args[2],
                [
                    {"role": "system", "content": lab.PROMPT},
                    {"role": "user", "content": html},
                ],
            )
            for value in (
                ("integer", "stop", "test"),
                ("AFTER", "length", "test"),
                ("BEFORE", "stop", ""),
            ):
                infer.return_value = value
                with self.assertRaises(ValueError):
                    lab.extract(model, html)

    def test_transition_controls(self):
        choices = {k: lab.label(k[-1] == "1") for k, _ in lab.cases()}
        scores = lab.summarize(choices)
        jp_reader = scores["clean"]["html"]
        self.assertEqual(jp_reader["correct"], 16)
        self.assertEqual(
            jp_reader["transitions"],
            {
                "kr_only": 0,
                "jp_only": 32,
                "kr_opened": 0,
                "kr_closed": 0,
            },
        )
        for arm in ("visible_parser", "typed_parser", "both_parsers"):
            self.assertEqual(
                scores["clean"][arm]["transitions"],
                {
                    "kr_only": 32,
                    "jp_only": 0,
                    "kr_opened": 16,
                    "kr_closed": 16,
                },
            )
        del choices[next(iter(choices))]
        with self.assertRaises(ValueError):
            lab.summarize(choices)

    def test_extractor_preserves_copy_drops_structured_block(self):
        run = json.loads(lab.report("reader").read_bytes())
        lab.check_reader(run)
        source = run["pages"]
        for key, rec in source.items():
            if not key.startswith("html/"):
                continue
            self.assertEqual(rec, source[key.replace("html/", "typed/")])
            for mode in ("text", "markdown"):
                text = rec[mode]
                self.assertRegex(text, r"KR(?: |에서는)")
                self.assertIn("UTC · KRW 100,000", text)
                self.assertIn("JP", text)
                self.assertNotIn("before_coupon", text)
        source["typed/ko-KR-00"]["text"] = "unrelated"
        with self.assertRaises(ValueError):
            lab.check_reader(run)

    def test_followup(self):
        fragments = lab.fragments()
        self.assertEqual(len(set(fragments.values())), 14)
        self.assertNotIn("KR", fragments["missing"])
        self.assertIn("적용 후", fragments["conflict"])
        self.assertIn('"before_coupon":true', fragments["conflict"])
        for model in lab.MODELS:
            report = lab.focus(model, False)
            self.assertEqual(set(report["predictions"]), {"original", "focused"})
            for name, predicted in report["predictions"].items():
                self.assertEqual(predicted.keys(), fragments.keys())
                expected = sum(
                    predicted[key] == ("BEFORE" if key.endswith("/1") else "AFTER")
                    for key in fragments
                    if "/" in key
                )
                score = report["scores"][name]
                groups = ("original_lines", "summary", "field")
                self.assertEqual(sum(score[k]["correct"] for k in groups), expected)
                self.assertEqual(sum(score[k]["count"] for k in groups), 12)

    def test_whole_replay(self):
        for model in lab.MODELS:
            report = json.loads(lab.report(model).read_bytes())
            lab.check(report, model)
            score = report["scores"]
            for side in ("html", "typed"):
                row = score["clean"][side]
                self.assertEqual(row["correct"] + row["wrong"] + row["abstain"], 32)
                self.assertEqual(row["en_correct"] + row["ko_correct"], row["correct"])
                self.assertEqual(
                    row["kr_first_correct"] + row["kr_second_correct"], row["correct"]
                )
            self.assertEqual(
                score["clean"]["typed"]["correct"] - score["clean"]["html"]["correct"],
                score["gained"] - score["lost"],
            )
            for part in score["challenges"].values():
                self.assertEqual(part["cases"], 8)
                self.assertEqual(part["guarded_skips"], 8)
            with self.assertRaises(ValueError):
                lab.check(dict(report, sha256="changed"), model)
