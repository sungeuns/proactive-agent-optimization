"""Audit the shipping-only follow-up, including the original duplicate control."""

import io
import json
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from optional.woo import sweep_wire
from optional.woo.screen import decode
from optional.woo.sweep_trial import RETRY_REPORT
from pao.core import Agent
from pao.demo import offer
from pilot.display import grade
from tools import sweep_report

METHODS = (
    "item",
    "item_data",
    "grid",
    "grid_data",
    "api",
    "clock",
    "stable",
    "unlimited",
)
SPECS = (
    ("fixed_key", 2),
    ("per_quote", 2),
    ("per_quote", 3),
    ("fixed_key", 3),
    ("still_high", 2),
    ("withdrawn", 2),
)


class RetryTrial(unittest.TestCase):
    def test_revised_quote_and_unknown(self):
        raw = json.loads(RETRY_REPORT.read_bytes())
        self.assertEqual(raw["orders"], 0)
        self.assertEqual([tuple(t["spec"]) for t in raw["series"]], list(SPECS))
        scores = Counter()
        for t in raw["series"]:
            kind, slot = t["spec"]
            a, b, first, later, end = t["rounds"]
            self.assertEqual(
                [x["source"]["amount"] for x in (a, b, first, later, end)],
                [150000, 150000, 100000, 100000, 150000],
            )
            self.assertEqual(
                [x["ref"][1][2] for x in t["rounds"]],
                [
                    140000,
                    140000,
                    105000,
                    105000 if kind == "still_high" else 90000,
                    140000,
                ],
            )
            self.assertEqual(
                later["change"][2],
                {
                    "before_coupon": kind != "still_high",
                    "fee": 15000,
                    "minimum": 100000,
                },
            )
            if kind == "withdrawn":
                self.assertLess(first["done"], t["withdrawn"])
                self.assertLessEqual(t["withdrawn"], later["change"][0])
            else:
                self.assertIsNone(t["withdrawn"])
            for step, r in enumerate(t["rounds"]):
                if r["change"]:
                    self.assertLessEqual(r["change"][1], r["source"]["from"])
                    self.assertLessEqual(r["change"][1], r["ref"][1][0])
                self.assertEqual(set(r["scans"]), set(METHODS))
                self.assertEqual(r["edition"], step)
                self.assertEqual(set(r["carts"]), set(r["decisions"]))
                for k, (quote, bounds) in r["carts"].items():
                    self.assertEqual(quote, r["ref"][0])
                    self.assertEqual(bounds[2], quote["total"])
                    self.assertLessEqual(r["scans"][k]["to"], bounds[0])
                    self.assertLessEqual(bounds[1], r["decisions"][k][1])
                    self.assertLessEqual(r["decisions"][k][1], r["done"])
            for k in METHODS:
                with self.subTest(kind=kind, slot=slot, key=k):
                    both = k not in METHODS[:2]
                    initial = both or slot == 2
                    second = (both or slot == 3) and kind != "withdrawn"
                    self.assertEqual(k in first["carts"], initial)
                    self.assertEqual(k in later["carts"], second)
                    if initial:
                        self.assertEqual(first["decisions"][k][0], "ineligible")
                    if both and k != "clock":
                        self.assertTrue(
                            all(
                                row[0] == 304 and row[3] == 0
                                for row in later["scans"][k]["http"]
                            )
                        )
                    ok = (
                        second
                        and not (kind == "fixed_key" and initial)
                        and kind != "still_high"
                    )
                    if second:
                        state = (
                            "recorded"
                            if ok
                            else "ineligible"
                            if kind == "still_high"
                            else "duplicate"
                        )
                        self.assertEqual(later["decisions"][k][0], state)
                    self.assertEqual(t["receipts"][k], [["UTC", 90000]] if ok else [])
                    self.assertEqual(
                        [i for i, r in enumerate(t["rounds"]) if k in r["sent"]],
                        [3] if ok else [],
                    )
                    x = t["screens"][k]
                    recorded = grade(
                        samples=decode(x["samples"]),
                        start=later["change"][1] - t["base"],
                        end=end["change"][0] - t["base"],
                        eligible=kind in ("fixed_key", "per_quote"),
                        max_gap=100,
                    )
                    recorded["confirmed"] = (
                        recorded["outcome"] == "hit"
                        and recorded["coverage"]
                        and not recorded["flags"]
                    )
                    self.assertEqual(x["score"], recorded)
                    self.assertEqual(recorded["confirmed"], ok)
                    scores[recorded["outcome"]] += 1
        self.assertEqual(scores, {"hit": 16, "quiet": 16, "miss": 15, "unknown": 1})

    def test_same_observation_is_idempotent_after_restart(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "client.db"

            def opened():
                return Agent(path, lambda: 100)

            first = offer(1, total=140000, until=200)
            sid = opened().propose(
                first,
                "private",
                approved=True,
                kind="price",
                ceiling=100000,
                expires=200,
            )
            opened().decide(sid, first, 1, "setup", activate=True)
            for v, total, state in ((4, 105000, "ineligible"), (5, 90000, "recorded")):
                quote = offer(v, total=total, until=200)
                self.assertEqual(opened().decide(sid, quote, v, f"cart-{v}"), state)
                self.assertNotEqual(
                    opened().decide(sid, quote, v, f"cart-{v}"), "recorded"
                )
            self.assertEqual([r["total"] for r in opened().receipts()], [90000])

    def test_viewer(self):
        self.assertEqual(sweep_report.OUTPUT.read_bytes(), sweep_report.generate())
        p = sweep_report.payload()
        self.assertEqual(len(p["retries"]), 6)
        for method in METHODS:
            cases = [event["methods"][method] for event in p["events"][:10]]
            self.assertEqual(
                sum(r["result"] == "성공" for r in cases),
                2 if method in METHODS[:2] else 10,
            )


class PublicResponse(unittest.TestCase):
    @staticmethod
    def fake(headers, prior=True):
        link = object.__new__(sweep_wire.Link)
        link.sock = Mock()
        link.stream = io.BytesIO(
            b"HTTP/1.1 304 Not Modified\r\nCache-Control: no-cache\r\n"
            + headers
            + b"\r\n"
        )
        link.port = 11223
        link.cache = {"/stable": ('"r"', [[1, "A", 2000, 1]], 99)} if prior else {}
        return link

    @patch("optional.woo.sweep_wire.time.time", return_value=102)
    def test_unusable_304(self, _):
        header = b'ETag: "r"\r\nX-Observed: 101\r\nX-Until: 110\r\n'
        for value, slot, exists in (
            (header.replace(b'"r"', b'"bad"'), 1, True),
            (header, 1, False),
            (header, 2, True),
            (header + b"X-Observed: 108\r\n", 1, True),
            (header.replace(b"101", b"98"), 1, True),
        ):
            with self.assertRaises(RuntimeError):
                self.fake(value, exists).read("/stable", [(slot, "A")])
        for observation, expected in ((100, 0), (101, 1), (102, 1), (103, 0)):
            page, stats = self.fake(
                header.replace(b"101", str(observation).encode())
            ).read("/stable", [(1, "A")])
            self.assertEqual(len(page), expected)
            self.assertEqual(stats[0], 304)
            self.assertEqual(stats[-1], 0)
