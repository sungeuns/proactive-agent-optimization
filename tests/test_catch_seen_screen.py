"""Replay both interventions without a shop or a screen. Reject inconsistent evidence."""

import base64
import io
import json
import sys
import unittest
import zlib
from contextlib import redirect_stdout
from copy import deepcopy
from unittest.mock import patch

from optional import catch_seen as run
from optional import catch_seen_fields as fields
from optional import catch_seen_review as audit
from tools import offerwatch_catch_seen_cli as cli


class EqualBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = run.pair()

    def test_inverse_conditions(self):
        for doc, n in zip(self.runs, [9, 1], strict=True):
            report = doc["report"]
            self.assertEqual(report["first"]["carts"], 20)
            self.assertEqual(report["first"]["first"], 10)
            self.assertEqual([report[m]["first"] for m in run.MODES], [10 - n, n, 10])
            for m in run.MODES:
                r = report[m]
                self.assertEqual(r["carts"], 10)
                self.assertEqual(r["repeats"] + r["first"], 10)
                self.assertEqual(r["cumulative"], 10 + r["first"])
                self.assertLess(r["first_ms"][1], 1000)
                self.assertGreaterEqual(r["visible_ms"][0], 3000)
            self.assertEqual(len(doc["log"]), 8)
            self.assertEqual(doc["reopen"]["remaining"], 10)
            self.assertEqual(doc["cancel"]["status"], "cancelled")

    def test_changed_records(self):
        for group, key, value in [
            ("reopen", "visible", 11),
            ("before", "orders", 1),
            ("templates", "WX-101", {}),
            ("cancel", "status", "current"),
        ]:
            d = deepcopy(self.runs[0])
            d[group][key] = value
            with self.assertRaises((ValueError, KeyError)):
                audit.verify(d)

    def test_wrong_queues_and_cart(self):
        for target in ("queue", "bill", "unknown", "oracle", "history"):
            d = deepcopy(self.runs[1])
            row = d["visits"][0]
            if target == "queue":
                row["withdraw"]["WX-102"]["queue"][2] = [1, 0]
            if target == "bill":
                row["bills"][0]["fee"] = 0
            if target == "oracle":
                row["oracle"][0]["total"] -= 1
            if target == "unknown":
                frames = json.loads(zlib.decompress(base64.b64decode(row["frames"])))
                frames["WX-102"]["unknown"] += 1
                row["frames"] = base64.b64encode(
                    zlib.compress(run.w.encode(frames).encode())
                ).decode()
            if target == "history":
                d["visits"][1]["selection"]["remaining"] = 1
            with self.subTest(target=target), self.assertRaises(ValueError):
                audit.verify(d)


class Signals(unittest.TestCase):
    def test_same_price_renewal_before_expiry(self):
        # Near-identical public hints can miss an entire replacement.
        pages = [[(0, 2, -2, 10)], [(0, 2, 1, 10)]]
        for policy, index in fields.KEYS.items():
            score = fields.run(pages, [0, 1], index)
            self.assertEqual(score["unique"], int(policy in ("start", "both")))

    def test_interim_revision_matters(self):
        pages = [[(0, 2, -2, 10)], [(0, 2, -2, 3)], [(0, 2, 4, 10)]]
        end = fields.run(pages, [0, 1, 4], fields.KEYS["end"])
        self.assertEqual((end["checks"], end["unique"]), (2, 1))
        self.assertEqual(
            fields.run(pages, [0, 1, 4], fields.KEYS["price"])["missed"], 1
        )

    def test_counterfactuals(self):
        result = fields.report()
        self.assertEqual(fields.FILE.read_bytes(), fields.encode(result) + b"\n")
        scores = result["scores"]
        self.assertEqual(scores["price"]["unique"], 701)
        self.assertEqual(
            scores["price"]["by_first_miss"]["netiv"],
            [[12, -9, 18, 12, 18, 30], [13, -9, 18, 13, 32, 24]],
        )
        self.assertEqual(
            [scores[k]["checks"] for k in ("price", "start", "end", "both")],
            [715, 772, 863, 864],
        )
        self.assertTrue(
            all(scores[k]["first"] == 755 for k in ("start", "end", "both"))
        )

    def command(self, cmd, raw=b"", code=0):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["CheckEnd.pyz", cmd]),
            patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))),
            redirect_stdout(output),
        ):
            self.assertEqual(cli.main(), code)
        return json.loads(output.getvalue())

    def test_offline_advice(self):
        data = self.command("seen-example")
        result = self.command("seen-start", run.w.encode(data).encode())
        self.assertEqual(result["preexisting"], ["WX-1"])
        self.assertEqual(result["check"], ["WX-3", "WX-2", "WX-4"])
        for raw in (
            b"[]",
            b'{"approved":1,"approved":2}',
            run.w.encode(data | {"consent": False}).encode(),
        ):
            self.assertEqual(self.command("seen-start", raw, 2), {"status": "hold"})
