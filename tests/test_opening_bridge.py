"""Exercise timing and private inbox decisions independently of both MCP SDKs."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from optional.catalog_bridge import project
from optional.opening_bridge import MARKET, REPORT, decide, product, window
from pao.core import Agent, iso
from pao.demo import offer
from pao.schedule import Schedule


class OpeningBridgeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now = 100
        self.agent = Agent(Path(folder.name) / "local.sqlite", lambda: self.now)
        base = offer(1, 5298, currency="USD", until=160)
        self.sid = self.agent.propose(
            base, "local", approved=True, ceiling=4298, kind="price", expires=200
        )
        self.agent.decide(self.sid, base, 1, "baseline", activate=True)
        calendar = Schedule(self.agent)
        calendar.approve(self.sid, approved=True, market=MARKET, offset=2)
        calendar.suggest(
            self.sid, sku="Q", market=MARKET, revision=77, start=110, end=130
        )
        self.now = 112
        self.ticket = calendar.claim()
        self.result = {
            "status": "ready",
            "sku": "Q",
            "currency": "USD",
            "version": 2,
            "observed_at": 112,
            "valid_until": 160,
            "total": 4298,
        }

    def test_javascript_extract_returns_only_a_future_interval(self):
        raw = product(validFrom=iso(110), validThrough=iso(130), price="0.01")
        self.assertEqual(window(raw, 100), {"start": 110, "end": 130})
        self.assertIsNone(window(raw, 110))
        self.assertIsNone(window(raw.replace('"Q"', '"K"'), 100))
        self.assertIsNone(window(raw.replace('"USD"', '"KRW"'), 100))

    def test_ttl_freshness_alone_misses_the_due_boundary(self):
        for observed in (109, 110, 111):
            cached = {**self.result, "observed_at": observed}
            self.assertEqual(project(cached, "Q", "USD", 112)["total"], 4298)
            self.assertEqual(decide(self.agent, self.ticket, cached), "predates_due")
        self.assertEqual(self.agent.receipts(), [])
        self.assertEqual(self.agent.watch(self.sid)["version"], 1)

    def test_exact_due_observation_and_one_receipt(self):
        self.assertEqual(decide(self.agent, self.ticket, self.result), "recorded")
        self.assertEqual(decide(self.agent, self.ticket, self.result), "inactive")
        (receipt,) = self.agent.receipts()
        self.assertEqual((receipt["total"], receipt["valid_until"]), (4298, 130))

    def test_expiry_in_transit_or_during_inbox_write(self):
        self.now = 130
        self.assertEqual(decide(self.agent, self.ticket, self.result), "outside")
        self.agent.clock = Mock(side_effect=[128, 129, 130])
        self.assertEqual(decide(self.agent, self.ticket, self.result), "inactive")
        self.assertEqual(self.agent.receipts(), [])

    def test_mismatched_or_withheld_offer_never_reaches_inbox(self):
        for changes in (
            {"currency": "KRW"},
            {"sku": "S"},
            {"observed_at": 113},
            {"ceiling": 4298},
        ):
            with self.assertRaises(ValueError):
                decide(self.agent, self.ticket, {**self.result, **changes})
        sold = {**self.result, "status": "sold_out", "total": None}
        self.assertEqual(decide(self.agent, self.ticket, sold), "withheld")
        self.assertEqual(self.agent.receipts(), [])

    def test_saved_controls_and_cost(self):
        report = json.loads(REPORT.read_text(encoding="utf-8"))
        self.assertEqual(report["read_revisions"], [1, 1, 2, 3, 4])
        self.assertEqual((report["setup_reads"], report["scheduled_reads"]), (2, 3))
        self.assertEqual(
            report["without_reads"], ["cancelled", "no_permission", "revoked"]
        )
        claims = report["claims"]
        self.assertEqual(claims["pre_opening"]["observation_minus_due"], -1)
        self.assertEqual(claims["pre_opening"]["decision"], "predates_due")
        self.assertEqual(claims["over_limit"]["total_cents"], 4299)
        self.assertEqual(claims["over_limit"]["decision"], "ineligible")
        self.assertEqual(claims["at_limit"]["decision"], "recorded")
        self.assertEqual(report["provisional_local_receipts"], 1)
        self.assertEqual(report["receipt_cents"], 4298)
        self.assertEqual(len(report["protocols"]), 2)
