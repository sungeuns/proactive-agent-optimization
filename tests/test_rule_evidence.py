"""Verify recorded raw traces and the packaged comparison without a mail server."""

import copy
import json
import unittest

from optional import rule_evidence as e
from optional import rule_page, rule_series
from optional.woo.rule_mail import KEYS, body_of, decode, documents, wire
from tools import rule_notice


class RuleEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(e.OUT.read_bytes())["rows"]

    def test_regrade_and_export(self):
        logged = {"first": e.read(), "repeat": e.read(True)}
        self.assertEqual(logged, json.loads(e.EXAMPLE.read_bytes()))
        self.assertEqual(rule_page.page(logged), rule_page.PAGE.read_text())
        for records in logged.values():
            self.assertEqual(sum(v["eligible"] for v in records), 24)
            for row in records:
                self.assertEqual(row["by"]["digest"]["count"], 1)
                self.assertEqual(
                    row["by"]["single"]["count"], 192 if row["band"] == "wide" else 48
                )
                if not row["eligible"]:
                    self.assertFalse(
                        any(v["record"] or v["hit"] for v in row["by"].values())
                    )
                if row["case"][0] == "missed":
                    self.assertEqual(
                        [
                            row["by"][k]["record"]
                            for k in ("cached", "delta", "recover")
                        ],
                        [0, 0, 1],
                    )

    def test_serialized_changes_include_bootstrap_and_restoration(self):
        data = json.loads(rule_series.FILE.read_bytes())
        for size, trial in data.items():
            self.assertEqual(trial, rule_series.series(int(size)))
        for size, base, every, want in (
            ("48", "digest", 0, (17, 17)),
            ("48", "digest", 10, (None, None)),
            ("192", "digest", 5, (4, 16)),
            ("192", "common", 0, (27, 27)),
            ("192", "common", 10, (None, None)),
        ):
            ratios = rule_series.tracks(data[size], base, every)
            self.assertEqual(rule_series.first_and_stable(ratios, 10), want)
            self.assertLess(max(ratios), 100)

    def test_raw_measurements_required(self):
        for change in [
            lambda r: r["receipts"]["single"].clear(),
            lambda r: r["control"]["quote"].update(shipping=1),
            lambda r: r["read"]["tag"]["reads"][0].__setitem__(4, []),
            lambda r: r["sent"]["digest"]["sent"][0].__setitem__(3, 1),
            lambda r: r["order"].reverse(),
            lambda r: r["screens"]["cached"]["score"].update(outcome="miss"),
            lambda r: r["unknown"].clear(),
        ]:
            r = copy.deepcopy(self.raw[0])
            change(r)
            with self.assertRaises(ValueError):
                e.audit(r, 0, e.PLAN[0], 48)

    def test_browser_samples(self):
        old = rule_notice.snapshot(e.EXAMPLE.with_name("before.json"))
        for key, body in rule_page.samples().items():
            price, basis, gap = key.split("-")
            fresh = rule_notice.apply(old, body)
            if gap == "1":
                self.assertIsNone(fresh)
                continue
            self.assertEqual(fresh["prices"]["UTC"], int(price))
            self.assertEqual(fresh["rule"]["before_coupon"], basis == "before")
        self.assertEqual(
            rule_page.samples()["100000-before-0"] + "\n",
            e.EXAMPLE.with_name("change.html").read_text(),
        )

    def test_all_mail_bodies_are_readable(self):
        row = self.raw[16]
        for i, k in enumerate(KEYS):
            for body in documents(k, row["current"], row["prior"]):
                raw = wire(i, body)
                self.assertEqual(body_of(i, raw), body)
                with self.assertRaises(ValueError):
                    body_of((i + 1) % 8, raw)
                result = decode(k, row["old"], body)
                self.assertEqual(result["rule"], row["current"]["rule"])
                expected = row["old"] if k == "cached" else row["current"]
                for sku, price in result["prices"].items():
                    self.assertEqual(expected["prices"][sku], price)
