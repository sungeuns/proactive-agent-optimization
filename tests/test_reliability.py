"""Targeted reliability checks. The full history sweep is an explicit command."""

import json
import tempfile
import threading
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from experiments import reliability as trial
from pao.http import Lab


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def test_cancel_blocks_all_verified_in_flight_registrations(self):
        with Lab(self.tmp, clock=lambda: trial.START, auto=False) as lab:
            product = trial.products(77, 0)[0]
            baseline = product.quote(1)
            lab.publish(baseline)
            sid = lab.agent.propose(
                baseline,
                lab.callback,
                approved=True,
                ceiling=product.ceiling,
                kind=product.kind,
                expires=trial.START + 3600,
            )
            params = lab.params(sid)
            verified = threading.Barrier(3, timeout=2)
            release = threading.Event()
            register = lab.shop.register

            def delayed(*args):
                verified.wait()
                if not release.wait(2):
                    raise TimeoutError
                return register(*args)

            with (
                patch.object(lab.shop, "register", new=delayed),
                ThreadPoolExecutor(2) as pool,
            ):
                attempts = [
                    pool.submit(lab.rpc, "events/subscribe", params) for _ in range(2)
                ]
                try:
                    verified.wait()
                    lab.revoke(sid)
                finally:
                    release.set()
                for attempt in attempts:
                    with self.assertRaises(ValueError):
                        attempt.result(timeout=3)
            self.assertEqual(lab.counts["verified"], 2)
            self.assertEqual(lab.publish(product.quote(3)), 0)
            self.assertFalse(lab.shop._registering)
            self.assertFalse(lab.shop._cancelled)
            self.assertFalse(lab.agent.receipts())

    def test_unknown_unsubscribe_never_allocates_a_row(self):
        with Lab(self.tmp, auto=False) as lab:
            for i in range(30):
                reply = lab.rpc(
                    "events/unsubscribe",
                    {
                        "name": "offer.changed",
                        "arguments": {"sku": "Q", "grant": f"unknown-{i}"},
                        "delivery": {"mode": "webhook", "url": lab.callback},
                    },
                )
                self.assertEqual(reply, {})
            with lab.shop.transaction() as db:
                self.assertEqual(
                    db.execute("SELECT count(*) FROM subscriptions").fetchone()[0], 0
                )
            self.assertFalse(lab.shop._cancelled)
            self.assertFalse(lab.shop._registering)

    def test_persistent_bad_quote_uses_bounded_retries_then_recovers(self):
        now = trial.START
        with Lab(self.tmp, clock=lambda: now, auto=False) as lab:
            product = next(p for p in trial.products(1, 0) if p.scenario == "ordinary")
            lab.publish(product.quote(1))
            sid = lab.watch(
                product.sku, approved=True, ceiling=product.ceiling, kind=product.kind
            )
            lab.publish(product.quote(5))
            with patch.object(
                lab.store, "route", return_value=(200, {"total": 700000})
            ):
                for delay in (0, 1, 3, 7):
                    now = trial.START + delay
                    lab.flush()
            self.assertEqual(lab.counts["attempts"], 4)
            self.assertIsNone(lab.shop.next_due())
            self.assertEqual(lab.agent.watch(sid)["version"], 1)
            self.assertEqual(lab.agent.receipts(), [])
            lab.publish({**product.quote(5), "version": 6})
            lab.flush()
            self.assertEqual([r["version"] for r in lab.agent.receipts()], [6])

    def test_small_cold_restart_and_fault_mix(self):
        cases = {"setup_sale", "corrected", "withdraw_before_retry", "incomplete_quote"}
        batch = [p for p in trial.products(42, 1) if p.scenario in cases]
        counts = Counter()
        rows = trial.run_wave(self.tmp, batch, counts)
        self.assertEqual((counts["histories"], counts["exact_histories"]), (20, 20))
        self.assertEqual(counts["revived_subscriptions"], 0)
        self.assertEqual(counts["malformed_reads"], 2)
        seen = {r["scenario"]: r["outcomes"]["target"]["actual"] for r in rows}
        self.assertEqual(seen["incomplete_quote"][0][:2], [5, 391])
        self.assertEqual(seen["setup_sale"][0][:2], [2, 0])
        self.assertEqual(seen["withdraw_before_retry"], [])
        self.assertEqual(seen["corrected"], [])

    def test_saved_sweep_coverage_and_independent_labels(self):
        report = json.loads(trial.REPORT.read_text(encoding="utf-8"))
        self.assertEqual(report["seed"], trial.SEED)
        self.assertEqual(report["waves"], trial.WAVES)
        self.assertTrue(trial.passed(report))
        products = report["products"]
        summary = report["summary"]
        self.assertEqual(len(products), 192)
        self.assertEqual(
            Counter(p["scenario"] for p in products),
            Counter({s: 12 for s in trial.SCENARIOS}),
        )
        self.assertEqual(
            (summary["histories"], summary["catalog_changes"]), (960, 1536)
        )
        self.assertEqual(
            summary["queued"],
            sum(n for k, n in summary.items() if k.startswith("outbox_")),
        )
        self.assertEqual(summary["observed_receipts"], 228)
        self.assertEqual((summary["v5_hits"], summary["v5_opportunities"]), (72, 108))
        receipts = []
        for p in products:
            self.assertEqual(set(p["outcomes"]), set(trial.ROLES))
            for role, observed in p["outcomes"].items():
                self.assertTrue(observed["exact"])
                actual = observed["actual"]
                if role in ("cancel", "expires", "cancel_during_setup"):
                    self.assertFalse(actual)
                self.assertEqual(
                    actual,
                    [] if observed["expected"] is None else [observed["expected"]],
                )
                receipts.extend(actual)
        self.assertEqual(
            Counter((v, t) for v, t, _ in receipts),
            {(2, 0): 12, (5, 390): 36, (5, 391): 36, (7, 450): 144},
        )
