"""Offline regression tests for two frozen Store API runs and host decisions."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from itertools import product
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from optional.woo import cart_window as study
from tools import cart_window as host


class CartEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(study.REPORT.read_bytes())

    def test_frozen_results_and_public_product_markup(self):
        with patch.object(study, "store", side_effect=AssertionError("No live store")):
            study.verify(self.report)
        for run in self.report["stores"]:
            stats = run["audit"]["stats"]
            expected = {
                "price": (5, 11, 0),
                "saved": (4, 4, 1),
                "native_before_change": (4, 4, 1),
                "native_current": (5, 4, 0),
                "tag_only": (5, 2, 0),
                "line": (5, 0, 0),
            }
            self.assertEqual(set(stats), set(expected))
            for key, (correct, false, missed) in expected.items():
                self.assertEqual(
                    stats[key],
                    {
                        "eligible": 5,
                        "correct": correct,
                        "false": false,
                        "missed": missed,
                    },
                )
            rows = run["rows"]
            self.assertEqual(rows["extend"]["public"], rows["reused"]["public"])
            self.assertEqual(rows["extend"]["quote"], rows["reused"]["quote"])
            self.assertEqual(
                rows["extend"]["window"]["campaign"],
                rows["reused"]["window"]["campaign"],
            )
            self.assertNotEqual(
                rows["extend"]["window"]["instance"],
                rows["reused"]["window"]["instance"],
            )
            for lead in (90, 180):
                reused = study.example(run, "reused", lead)
                self.assertTrue(study.native(rows["reused"]["public"], reused))
                self.assertEqual(host.evaluate(**reused), "campaign")
                self.assertEqual(
                    host.evaluate(**study.example(run, "extend", lead)), "candidate"
                )
            replay = run["replay"]
            self.assertEqual(
                (
                    replay["pairs"],
                    replay["actionable"],
                    replay["line"],
                    replay["line_false"],
                ),
                (2880, 299, 299, 0),
            )

    def test_evidence_tampering(self):
        for path, value in (
            (("orders",), 1),
            (("versions", "timezone"), "Asia/Seoul"),
            (("controls", "invalid", "exposed"), True),
            (("controls", "unlisted", "calls"), 0),
            (("rows", "relist", "public"), [None, None]),
            (("rows", "reused", "window", "check"), "c" * 32),
            (("rows", "extend", "added_bytes"), 0),
            (("rows", "cancel", "window"), {}),
            (("rows", "empty", "calls"), []),
            (("rows", "freight", "quote", "shipping"), 0),
            (("rows", "119", "window", "until"), 1),
            (("rows", "retag", "window", "campaign"), "lamp-dec"),
            (("audit", "stats", "line", "false"), 1),
            (("replay", "pairs"), 0),
        ):
            with self.subTest(path=path):
                report = deepcopy(self.report)
                target = report["stores"][1]
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(ValueError):
                    study.verify(report)
        for change in (
            {"plugin_sha256": "broken"},
            {"stores": self.report["stores"][:1]},
        ):
            with self.assertRaises(ValueError):
                study.verify(self.report | change)

    def test_regenerated_audit_cannot_hide_broken_identity(self):
        for target, source in (
            ("reused", "unchanged"),
            ("relist", "retag"),
            ("extend", "reused"),
        ):
            report = deepcopy(self.report)
            run = report["stores"][1]
            rows = run["rows"]
            rows[target]["window"]["instance"] = rows[source]["window"]["instance"]
            run["audit"] = study.observations(run)
            with self.assertRaisesRegex(ValueError, "instance"):
                study.verify(report)

    def test_native_offer_timestamps_have_the_same_one_second_boundary(self):
        for run in self.report["stores"]:
            for name, duration in (("119", 119), ("unchanged", 120), ("121", 121)):
                args = study.example(run, name, 90)
                args["display"] = run["base"] + 30
                public = run["rows"][name]["public"]
                self.assertEqual(study.native(public, args), duration >= 120)
                self.assertEqual(
                    host.evaluate(**args), "candidate" if duration >= 120 else "late"
                )


class HostDecisions(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads(host.DEMO.read_bytes())["cases"]
        self.item = self.cases["extend"]

    def test_demo_twice_without_mutation(self):
        expected = {
            "extend": "candidate",
            "shorten": "late",
            "unchanged": "late",
            "cancel": "cart",
            "empty": "cart",
            "freight": "cart",
            "retag": "campaign",
            "relist": "campaign",
            "reused": "campaign",
            "revoked": "permission",
            "expired": "permission",
            "replay": "stale",
        }
        before = deepcopy(self.cases)
        for _ in range(2):
            self.assertEqual(
                {k: host.evaluate(**v) for k, v in self.cases.items()}, expected
            )
        self.assertEqual(self.cases, before)

    def test_one_second_on_each_side_of_both_deadlines(self):
        for lead, user_delta, sale_delta in product(
            (0, 1, 2, 180), (-1, 0, 1), (-1, 0, 1)
        ):
            with self.subTest(lead=lead, user=user_delta, sale=sale_delta):
                args = deepcopy(self.item)
                cutoff = args["display"] + (lead or 1)
                args["watch"].update(lead=lead, expires=cutoff + user_delta)
                args["data"]["window"]["until"] = cutoff + sale_delta
                expected = (
                    "permission"
                    if user_delta < 0
                    else "late"
                    if sale_delta < 0
                    else "candidate"
                )
                self.assertEqual(host.evaluate(**args), expected)

    def test_reception_freshness_is_separate_from_planned_display(self):
        now = self.item["now"]
        for requested, read, expected in (
            (-4, 0, "stale"),
            (-3, -3, "candidate"),
            (-3, -4, "stale"),
            (1, 1, "stale"),
            (0, 1, "stale"),
            (0, 0, "candidate"),
        ):
            args = deepcopy(self.item)
            args["data"]["request"] = now + requested
            args["data"]["window"]["read"] = now + read
            args["display"] = now + 115
            self.assertEqual(host.evaluate(**args), expected)
        self.assertEqual(
            host.evaluate(**(self.item | {"display": now - 1})), "permission"
        )

    def test_incomplete_and_wrongly_typed_inputs(self):
        for group in (("watch",), ("data",), ("data", "quote"), ("data", "window")):
            args = deepcopy(self.item)
            parent = args
            for k in group[:-1]:
                parent = parent[k]
            key = group[-1]
            source = parent[key]
            for malformed in (None, False, [], {}, 1, ""):
                parent[key] = malformed
                self.assertNotEqual(host.evaluate(**args), "candidate")
            for field in source:
                with self.subTest(group=group, field=field):
                    parent[key] = source.copy()
                    del parent[key][field]
                    self.assertNotEqual(host.evaluate(**args), "candidate")
        for path, bad in (
            ("watch.active", 1),
            ("watch.instance", "00000000-0000-0000-0000-000000000000"),
            ("watch.lead", True),
            ("watch.budget", 10**12),
            ("watch.permission", "bad name"),
            ("data.line_id", 11),
            ("data.unit", 99999),
            ("data.quote.decimals", False),
            ("data.quote.count", True),
            ("data.quote.coupon_applied", 0),
            ("data.quote.total", 100000.0),
            ("data.quote.currency", "USD"),
            ("data.quote.discount", -1),
            ("data.quote.sku", "WINDOW-2"),
            ("data.window.read", True),
            ("data.window.until", 10**12),
            ("data.window.extra", "unknown"),
            ("data.window.campaign", "lamp-dec2"),
            ("data.window.check", "0" * 32),
            ("data.request", False),
        ):
            with self.subTest(path=path):
                args = deepcopy(self.item)
                record = args
                *parts, last = path.split(".")
                for name in parts:
                    record = record[name]
                record[last] = bad
                self.assertNotEqual(host.evaluate(**args), "candidate")

    def test_budget_includes_freight_and_tax(self):
        args = self.item
        args["data"]["unit"] = 98000
        args["data"]["quote"].update(shipping=1500, tax=500)
        self.assertEqual(host.evaluate(**args), "candidate")
        args["watch"]["budget"] -= 1
        self.assertEqual(host.evaluate(**args), "cart")

    def test_concurrent_connections_and_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            dbfile = Path(temp) / "ledger.sqlite"
            barrier = Barrier(6, timeout=10)

            def once(_):
                with closing(sqlite3.connect(dbfile, timeout=10)) as db:
                    barrier.wait()
                    return host.reserve(db, **self.item)["status"]

            with ThreadPoolExecutor(max_workers=6) as pool:
                self.assertEqual(
                    Counter(pool.map(once, range(6))), {"candidate": 1, "duplicate": 5}
                )
            with closing(sqlite3.connect(dbfile)) as db:
                self.assertEqual(host.reserve(db, **self.item), {"status": "duplicate"})
                self.item["watch"].update(
                    permission="other", expires=self.item["display"] + 180
                )
                self.assertEqual(
                    host.reserve(db, **self.item),
                    {"status": "candidate", "total_krw": 100000, "seconds_left": 180},
                )
                self.assertEqual(
                    db.execute("SELECT count(*) FROM decided").fetchone(), (2,)
                )

    def test_cli_persists_only_success(self):
        with tempfile.TemporaryDirectory() as temp:

            def invoke(case):
                raw = subprocess.check_output(
                    [
                        sys.executable,
                        "-B",
                        host.__file__,
                        case,
                        "--ledger",
                        Path(temp) / "once.sqlite",
                    ],
                    cwd=temp,
                    timeout=10,
                )
                return json.loads(raw)

            self.assertEqual(invoke("revoked"), {"status": "permission"})
            self.assertEqual(invoke("shorten"), {"status": "late"})
            self.assertEqual(
                invoke("extend"),
                {"status": "candidate", "total_krw": 100000, "seconds_left": 299},
            )
            self.assertEqual(invoke("extend"), {"status": "duplicate"})
