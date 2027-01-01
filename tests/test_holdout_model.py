"""Offline reconstruction of model inputs, exact UTC instants and paired grades."""

import hashlib
import json
import unittest
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import patch

from optional import holdout_model as model


class FrozenInputs(unittest.TestCase):
    def test_frozen_blind_panel(self):
        self.assertEqual(
            model.frozen(),
            "a91157e0f0e14112351c631e2b613ca869b95ab54ce103889c12296c729d57f2",
        )
        rows = model.panel()
        self.assertEqual(
            Counter((r["language"], r["group"]) for r in rows),
            {
                (lang, g): n
                for lang in ("ko", "en")
                for g, n in (("fixed", 8), ("varied", 4), ("control", 2))
            },
        )
        plan = model.calls(rows)
        self.assertEqual(len(plan), 76)
        self.assertEqual(len({(i, arm) for i, arm, _ in plan}), 76)
        self.assertEqual(
            hashlib.sha256(json.dumps([m for _, _, m in plan]).encode()).hexdigest(),
            "3f0d0241df7af7d2f68f34cc1e79ef264fa4f452e5f2519a7b37e7532847f4df",
        )
        for i, arm, (prompt, body, grammar) in plan:
            self.assertEqual((prompt, grammar), (model.PROMPT, model.GRAMMAR))
            self.assertEqual(json.loads(body), rows[i]["content"][arm])
            self.assertNotIn("<", body)
            self.assertNotIn(">", body)
        for r in rows:
            if r["group"] == "control":
                self.assertEqual(set(r["content"]), {"text"})
                self.assertIsNone(r["price"])
                self.assertIsNone(r["end"])
                continue
            if r["group"] == "fixed":
                self.assertEqual((r["price"], r["end"]), (100000, 1938362645))
            else:
                self.assertNotEqual(r["price"], 100000)
                self.assertNotEqual(r["end"], 1938362645)
            text = r["content"]["text"]
            self.assertIn("OW-42", text)
            self.assertNotIn("<script", text)
            self.assertTrue(r["content"]["script"].startswith(text + "\n"))
            obj = json.loads(r["content"]["script"].removeprefix(text + "\n"))
            self.assertEqual(obj["sku"], "OW-42")
            self.assertEqual(obj["offers"]["price"], str(r["price"]))
            iso = datetime.fromtimestamp(r["end"], timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            self.assertEqual(obj["offers"]["validThrough"], iso)
            self.assertEqual(
                r["content"]["line"],
                text + f"\nSKU OW-42 | KRW {r['price']} | Ends {iso}",
            )

    def test_text_and_escaping(self):
        raw = "<head><title>drop</title></head><section hidden><p>drop</p></section><script>drop</script><style>drop</style><p>100,<span>000</span>원</p><p>A &amp; B</p>"
        self.assertEqual(model.visible(raw), "100,000원\nA & B")
        _, text, _ = model.request('<script>"value"</script>')
        self.assertNotIn("<script>", text)
        self.assertEqual(json.loads(text), '<script>"value"</script>')

    def test_zone_equivalence_and_wrong_answers(self):
        for date in (
            "20310605 030405 KST",
            "20310605 030405 +0900",
            "20310604 180405 UTC",
            "20310604 180405 Z",
            "20310604 140405 -0400",
        ):
            self.assertEqual(model.decode("100000 " + date), [100000, 1938362645])
        for answer, kind in (
            ("SKIP", "skip"),
            ("99999 20310605 030405 KST", "wrong_price"),
            ("100000 20310605 030406 KST", "wrong_end"),
            ("99999 20310605 030406 KST", "wrong_both"),
            ("100000 20310229 030405 KST", "invalid"),
            ("100000 20310605 030405 +0901", "wrong_end"),
            ("100000 20310605 030405 +0960", "invalid"),
        ):
            self.assertEqual(model.grade(answer, 100000, 1938362645), kind)
        self.assertEqual(model.grade("SKIP", None, None), "correct_skip")
        self.assertEqual(
            model.grade("100000 20310605 030405 KST", None, None), "false_positive"
        )


class RecordedEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads(model.REPORT.read_bytes())

    def test_offline_reconstruction(self):
        with patch.object(
            model, "isolate", side_effect=AssertionError("Offline checks only")
        ):
            model.verify(self.result)
        self.assertEqual(self.result["n"], 76)
        self.assertEqual(self.result["temperature"], 0)
        self.assertEqual(self.result["seed"], 128)
        for group in ("fixed", "varied"):
            rows = [r for r in self.result["rows"] if r["group"] == group]
            truth = [[r["price"], r["end"]] for r in rows]

            pairs = {
                arm: [
                    r["readings"][arm]["parsed"] == ref
                    for r, ref in zip(rows, truth, strict=True)
                ]
                for arm in model.ARMS
            }
            base = pairs["text"]
            for arm in ("text", "script", "line"):
                target = pairs[arm]
                tally = self.result["scores"][group][arm]
                self.assertEqual(tally["exact"], sum(target))
                self.assertEqual(tally["n"], len(rows))
                if arm != "text":
                    comparisons = Counter(zip(base, target, strict=True))
                    self.assertEqual(
                        (tally["gained"], tally["lost"]),
                        (comparisons[False, True], comparisons[True, False]),
                    )

    def test_independent_timestamp_conversion(self):
        for row in self.result["rows"]:
            for arm, reading in row["readings"].items():
                with self.subTest(
                    case=(row["group"], row["language"], row["index"], arm)
                ):
                    if reading["raw"] == "SKIP":
                        self.assertIsNone(reading["parsed"])
                        self.assertEqual(
                            reading["grade"],
                            "correct_skip" if row["price"] is None else "skip",
                        )
                        continue
                    price, date, time, zone = reading["raw"].split()
                    offset = {"UTC": "+0000", "KST": "+0900"}.get(zone, zone)
                    try:
                        stamp = datetime.strptime(
                            date + time + offset, "%Y%m%d%H%M%S%z"
                        )
                    except ValueError:
                        self.assertIsNone(reading["parsed"])
                        self.assertEqual(reading["grade"], "invalid")
                        continue
                    pair = [int(price), int(stamp.timestamp())]
                    self.assertEqual(reading["parsed"], pair)
                    if row["price"] is None:
                        self.assertEqual(reading["grade"], "false_positive")
                    else:
                        self.assertEqual(
                            reading["grade"] == "exact",
                            pair == [row["price"], row["end"]],
                        )

    def test_reject_altered_quotes_or_score(self):
        for path, value in (
            (("build",), "other"),
            (("temperature",), 1),
            (("rows", 0, "price"), 1),
            (("rows", 4, "content", "text"), "hidden input"),
            (("rows", 7, "readings", "line", "raw"), "invalid syntax"),
            (("rows", 8, "readings", "script", "grade"), "fake"),
            (("scores", "varied", "text", "exact"), -1),
            (("scores", "fixed", "line", "lost"), -1),
            (("requests_sha256",), ""),
        ):
            changed = deepcopy(self.result)
            target = changed
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                model.verify(changed)

    def test_reported_posthoc_example_echoes(self):
        example = model.PROMPT.split("Example format: ")[1]
        self.assertEqual(example, "78000 20320714 095204 KST")
        responses = []
        for row in self.result["rows"]:
            for arm, content in row["content"].items():
                self.assertNotIn("78000", content.replace(",", ""))
                responses.append(row["readings"][arm]["raw"])
        self.assertEqual(len(responses), 76)
        self.assertEqual(sum(r.startswith("78000 ") for r in responses), 71)
        self.assertEqual(responses.count(example), 17)
