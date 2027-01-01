"""Exercise the checked offline source and keep synthetic delay arms distinguishable."""

import base64
import hashlib
import io
import json
import re
import unittest
import zipfile
from copy import deepcopy
from unittest.mock import patch

from tools import swift_page as page


class SwiftPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(page.RESULT.read_bytes())
        cls.followup = json.loads(page.BEACON.read_bytes())
        cls.review = json.loads(page.REVIEW.read_bytes())
        cls.archive = page.kit.package()
        cls.html = page.render()

    def test_embedded_artifacts_match_trial(self):
        self.assertEqual(self.html, page.PAGE.read_text())
        (value,) = re.findall(
            r'<script id="data" type="application/json">([^<]+)</script>', self.html
        )
        self.assertEqual(json.loads(value), self.report)
        (payload,) = re.findall(
            r'<script id="archive" type="application/octet-stream">([^<]+)</script>',
            self.html,
        )
        raw = base64.b64decode(payload, validate=True)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), self.report["kit"])
        self.assertEqual(raw, self.archive)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("tools/swift.py", z.namelist())
            self.assertIn("README.ko.md", z.namelist())
            self.assertNotIn("tools/beacon.py", z.namelist())
            self.assertNotIn("tools/beacon_review.py", z.namelist())

    def test_followup_separate_data_and_scope(self):
        (value,) = re.findall(
            r'<script id="beaconData" type="application/json">([^<]+)</script>',
            self.html,
        )
        self.assertEqual(json.loads(value), self.followup)
        self.assertEqual(self.followup, page.beacon_check.report())
        self.assertLess(self.html.index('id="cost"'), self.html.index('id="beacon"'))
        self.assertLess(self.html.index('id="beacon"'), self.html.index('id="demo"'))
        for term in (
            "확인 뒤 가격이 바뀌면",
            "500ms마다 최대 8번",
            "카트 직전의 기준 조회 1회",
            "알림 제어기가 들어 있지 않습니다",
        ):
            self.assertIn(term, self.html)
        cases = self.followup["cases"]
        self.assertEqual({r["phase"] for r in cases.values()}, {"before", "during"})
        self.assertEqual({r["push"] for r in cases.values()}, {True, False})
        self.assertEqual({r["outage"] for r in cases.values()}, {True, False})
        for row in cases.values():
            self.assertEqual(
                set(row["methods"]), {"push", "html", "product", "text", "both"}
            )
            self.assertEqual(row["valid"], row["change"] in {"none", "same", "back"})
            for method in row["methods"].values():
                self.assertEqual(
                    method["hit"], row["valid"] and method["valid_ms"] >= 3000
                )

    def test_review_same_cases_and_independent_measurements(self):
        (value,) = re.findall(
            r'<script id="beaconReview" type="application/json">([^<]+)</script>',
            self.html,
        )
        self.assertEqual(json.loads(value), self.review)
        self.assertEqual(self.review, page.beacon_review_check.report())
        self.assertEqual(
            re.findall(r'data-round="([a-z]+)"', self.html), ["first", "review"]
        )
        self.assertIn("두 차례 독립적으로 시험", self.html)
        self.assertEqual(self.review["cases"].keys(), self.followup["cases"].keys())
        for row in self.review["cases"].values():
            methods = row["methods"]
            self.assertEqual(
                set(methods), {"push", "both", "direct", "select", "combined"}
            )
            self.assertEqual(methods["direct"]["probes"], methods["direct"]["http"])
            self.assertEqual(methods["both"]["probes"], 0)
            for mode in ("select", "combined"):
                self.assertLess(methods[mode]["probes"], methods[mode]["http"])

    def test_review_rejects_mismatched_conditions_and_probe_counts(self):
        stock = self.review["cases"]["stock"]
        self.assertGreaterEqual(
            stock["methods"]["push"]["unknown_ms"][0], stock["changed_ms"]
        )
        self.assertGreater(stock["methods"]["push"]["stale_ms"], 0)
        bad = deepcopy(self.review)
        bad["cases"]["stock"]["methods"]["push"].update(stale_ms=0, stale_seen=False)
        with self.assertRaises(ValueError):
            page.validate_beacon(bad, original=self.followup)
        for key in ("phase", "outage", "push", "change"):
            bad = deepcopy(self.review)
            bad["cases"]["same"][key] = (
                self.review["cases"]["notice"][key] if key != "outage" else True
            )
            with self.assertRaises(ValueError):
                page.validate_beacon(bad, original=self.followup)
        for count in (-1, False, 1.5, 9):
            bad = deepcopy(self.review)
            bad["cases"]["same"]["methods"]["select"]["probes"] = count
            with self.assertRaises(ValueError):
                page.validate_beacon(bad, original=self.followup)
        bad = deepcopy(self.review)
        bad["totals"]["combined"]["probes"] += 1
        with self.assertRaises(ValueError):
            page.validate_beacon(bad, original=self.followup)
        with (
            patch.object(page.beacon_review_check, "report", return_value=bad),
            self.assertRaises(ValueError),
        ):
            page.render()

    def test_followup_rejects_missing_or_mislabeled_measurements(self):
        for field in ("stale_seen", "stale_ms", "hit", "http", "bytes"):
            bad = deepcopy(self.followup)
            bad["totals"]["text"][field] += 1
            with self.assertRaises(ValueError):
                page.validate_beacon(bad)
        for k, value in (
            ("hit", 1),
            ("stale_ms", -1),
            ("gap_ms", False),
            ("bytes", 0.1),
            ("http", -1),
        ):
            bad = deepcopy(self.followup)
            next(iter(bad["cases"].values()))["methods"]["html"][k] = value
            with self.assertRaises(ValueError):
                page.validate_beacon(bad)
        bad = deepcopy(self.followup)
        row = next(iter(bad["cases"].values()))
        row["methods"].pop("text")
        with self.assertRaises(ValueError):
            page.validate_beacon(bad)
        bad = deepcopy(self.followup)
        row = next(r for r in bad["cases"].values() if not r["valid"])
        row["methods"]["push"].update(shown=True, valid_ms=3200, hit=True)
        with self.assertRaises(ValueError):
            page.validate_beacon(bad)
        with (
            patch.object(page.beacon_check, "report", return_value=bad),
            self.assertRaises(ValueError),
        ):
            page.render()

    def test_standalone_and_no_automatic_replay(self):
        self.assertIn("connect-src 'none'", self.html)
        self.assertIn("python3 -I -B OfferWatch-Swift.zip demo", self.html)
        self.assertIn("자동 재전송하지", self.html)
        visible = self.html.split('<div id="stressBox">', 1)[0]
        self.assertIn("카트 응답 시점에 배송비 포함 100,000원", visible)
        self.assertIn("이후 결제 금액은 보장되지 않습니다", visible)
        self.assertIn(
            "배송지만 적용되고 상품 추가가 실패했다면 묶음 요청을 다시 보내지", visible
        )
        self.assertNotIn("@SWIFT_", self.html)
        self.assertEqual(
            re.findall(r'(?:src|href)="([^"#][^"]*)"', self.html), ["wire.ko.html"]
        )
        self.assertEqual(
            set(re.findall(r'data-mode="([a-z]+)"', self.html)), set(page.MODES)
        )

    def test_close_and_rejected_cases(self):
        cases = self.report["cases"]
        stress = {name for name in cases if re.fullmatch("r[0-9]+", name)}
        self.assertTrue({f"r{t}" for t in range(500, 1201, 100)} <= stress)
        for key in stress:
            row = cases[key]
            left = row["deadline_ms"] - row["release_ms"]
            self.assertEqual(row["delay_ms"], 200)
            self.assertTrue(0 < left <= int(key[1:]))
            for m in row["methods"].values():
                self.assertEqual(m["hit"], m["checked_ms"] <= row["deadline_ms"])
        for name in ("above", "cancel"):
            row = cases[name]
            self.assertFalse(row["eligible"])
            self.assertTrue(
                all(not m["hit"] and not m["carts"] for m in row["methods"].values())
            )

    def test_request_reduction_and_internal_work(self):
        for row in self.report["cases"].values():
            if not row["eligible"]:
                continue
            for left, right in (("html", "htmlbatch"), ("api", "batch")):
                a, b = (row["methods"][k] for k in (left, right))
                self.assertEqual((a["http"], b["http"]), (5, 4))
                self.assertEqual((a["carts"], b["carts"]), (1, 1))
                self.assertEqual(a["callbacks"] + 1, b["callbacks"])

    def test_stale_or_incomplete_bundle(self):
        with self.assertRaises(ValueError):
            page.validate(self.report, self.archive + b"!second")
        for key in ("hit", *page.COSTS):
            bad = deepcopy(self.report)
            bad["totals"]["api"][key] += 1
            with self.assertRaises(ValueError):
                page.validate(bad, self.archive)
        bad = deepcopy(self.report)
        bad["cases"]["new"]["methods"].pop("batch")
        with self.assertRaises(ValueError):
            page.validate(bad, self.archive)
        with (
            patch.object(page.audit, "report", return_value=bad),
            self.assertRaises(ValueError),
        ):
            page.render()

    def test_reordered_cases_and_archived_deltas(self):
        records = deepcopy(self.report)
        records["cases"] = dict(reversed(records["cases"].items()))
        page.validate(records, self.archive)
        records["cases"]["new"]["deadline_ms"] = -1
        with self.assertRaises(ValueError):
            page.validate(records, self.archive)
