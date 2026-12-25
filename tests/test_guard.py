"""A proposal to stop or start a watch never changes a user's permissions."""

import hashlib
import json
import unittest
from collections import Counter

from optional import guard
from optional.intent import LABELS, MODELS, ROOT, SOURCE


class Screen(unittest.TestCase):
    def test_ambiguous_terms(self):
        watch = "WATCH"
        self.assertEqual(
            guard.screen("Please alert me if it drops below $9.99", watch), "ASK"
        )
        self.assertEqual(guard.screen("이번 주에 충분히 싸지면 알려줘", watch), "ASK")
        self.assertEqual(
            guard.screen("오늘 중 １０만 원 이하가 되면 알려줘", watch), watch
        )
        self.assertEqual(guard.screen("오늘 콘서트 취소표 알림 부탁해요", watch), watch)
        self.assertEqual(
            guard.screen("Stop notifications about that jacket", watch), "REVOKE"
        )
        self.assertEqual(
            guard.screen("기존 알림 전부 해제해 주세요", "QUIET"), "REVOKE"
        )
        self.assertEqual(
            guard.screen("Cancel the watch I just bought", "QUIET"), "QUIET"
        )
        self.assertEqual(
            guard.screen('Translate "stop notifications"', "QUIET"), "QUIET"
        )
        with self.assertRaises(ValueError):
            guard.screen("test", "BUY")

    def test_never_upgrades_other_intents_to_watch(self):
        for v in set(LABELS) - {"WATCH"}:
            self.assertNotEqual(guard.screen("Today under $20", v), "WATCH")

    def test_fresh_evidence(self):
        rows = [
            json.loads(x)
            for x in guard.TRANSFER.read_text(encoding="utf8").splitlines()
        ]
        first = [json.loads(x) for x in SOURCE.read_text(encoding="utf8").splitlines()]
        self.assertEqual(len({r["message"] for r in first + rows}), 136)
        self.assertEqual(
            Counter((r["lang"], r["expected"]) for r in rows),
            {(l, k): 8 for l in ("ko", "en") for k in LABELS},
        )
        for model in MODELS:
            report = json.loads((ROOT / "results" / f"guard-{model}.json").read_text())
            prior = json.loads((ROOT / "results" / f"intent-{model}.json").read_text())
            self.assertEqual(
                report["transfer_sha256"],
                hashlib.sha256(guard.TRANSFER.read_bytes()).hexdigest(),
            )
            self.assertEqual(
                report["rubric_sha256"], prior["prompt_sha256"]["criteria"]
            )
            self.assertEqual(report["runtime"], prior["runtime"])
            self.assertEqual(report["ids"], [r["id"] for r in rows])
            self.assertEqual(
                report["dev"], guard.analyze(first, prior["labels"]["criteria"])
            )
            self.assertEqual(report["transfer"], guard.analyze(rows, report["labels"]))
            for split in ("dev", "transfer"):
                m = report[split]
                self.assertEqual(
                    m["fixed"] - m["regressed"],
                    m["after"]["correct"] - m["before"]["correct"],
                )
