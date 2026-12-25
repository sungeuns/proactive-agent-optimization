"""Small HTTP recovery probes and a consistency audit of the larger paired report."""

import json
import tempfile
import unittest
from collections import Counter
from unittest.mock import patch

from experiments import reconnect as study
from experiments import reliability as histories
from pao.demo import offer
from pao.http import Lab


class ReconnectTests(unittest.TestCase):
    def test_only_approved_active_grants_are_read_once(self):
        now = histories.START
        with (
            tempfile.TemporaryDirectory() as folder,
            Lab(folder, clock=lambda: now, auto=False) as lab,
        ):
            lab.publish(offer(1, until=now + 3600))
            approved = lab.watch(approved=True)
            default_only = lab.watch(approved=True)
            cancelled = lab.watch(approved=True)
            expired = lab.watch(approved=True, ttl=10)
            lab.revoke(cancelled)
            now += 10
            lab.publish(offer(2, 650000, until=now + 60))
            permits = {approved, cancelled, expired}
            counts = Counter()
            initial = lab.counts["offer_reads"]
            study.reconcile(lab, permits, counts)
            study.reconcile(lab, permits, counts)
            self.assertFalse(permits)
            self.assertEqual(counts["extra_reads"], 1)
            self.assertEqual(counts["skipped_inactive"], 2)
            self.assertEqual(lab.counts["offer_reads"] - initial, 1)
            self.assertEqual([r["sub"] for r in lab.agent.receipts()], [approved])
            lab.flush()
            self.assertCountEqual(
                [r["sub"] for r in lab.agent.receipts()], [approved, default_only]
            )

    def test_revoke_during_reconnect_and_grant_replacement(self):
        now = histories.START
        with (
            tempfile.TemporaryDirectory() as folder,
            Lab(folder, clock=lambda: now, auto=False) as lab,
        ):
            lab.publish(offer(1, until=now + 3600))
            sid = lab.watch(approved=True)
            replacement = lab.watch(approved=True)
            lab.publish(offer(2, 650000, until=now + 60))
            get = lab.snapshot

            def race(sku):
                quote = get(sku)
                lab.revoke(sid)
                return quote

            permits = {sid}
            counts = Counter()
            with patch.object(lab, "snapshot", new=race):
                study.reconcile(lab, permits, counts)
            self.assertFalse(lab.agent.receipts())
            self.assertEqual(counts["read_inactive"], 1)
            self.assertEqual(lab.agent.watch(replacement)["state"], "active")
            lab.flush()
            self.assertEqual([r["sub"] for r in lab.agent.receipts()], [replacement])

    def test_correction_boundary_and_stale_hint(self):
        # No second sale for age_300 in odd waves.
        wave = 1
        group = [p for p in histories.products(12, wave) if p.scenario == "age_300"]
        for when, extra, catches in [
            (419, False, 0),
            (419, True, 1),
            (420, True, 0),
            (3600, True, 0),
        ]:
            counts, signals = study.measure(12, wave, when, extra, group)
            self.assertEqual(counts["v5_hits"], catches)
            self.assertEqual(len(signals), catches)
            self.assertEqual(counts["extra_reads"], 2 if extra and when < 3600 else 0)

    def test_full_panel_costs_and_boundaries(self):
        panels = json.loads(study.REPORT.read_text(encoding="utf-8"))["panels"]
        original = json.loads(histories.REPORT.read_text(encoding="utf-8"))["summary"]
        self.assertEqual(set(panels), set(study.PANELS))
        for label, panel in panels.items():
            self.assertEqual(panel["seed"], study.PANELS[label][0])
            self.assertEqual(
                [r["return_second"] for r in panel["rows"]],
                list(study.PANELS[label][1]),
            )
            self.assertEqual(study.summarize(panel["rows"]), panel["summary"])
            baseline = panel["summary"]["dispatch"]
            extra = panel["summary"]["one_read"]
            for counts in (baseline, extra):
                self.assertEqual(counts["positive"] + counts["negative"], 960)
                self.assertEqual(counts["exact_histories"], 960)
                self.assertEqual(counts["v5_hits"] + counts["v5_missed"], 108)
                self.assertEqual(
                    counts["duplicates"]
                    + counts["unexpected"]
                    + counts["revived_subscriptions"],
                    0,
                )
            self.assertEqual(baseline["attempts"], extra["attempts"])
            self.assertEqual(extra["extra_reads"] + extra["skipped_inactive"], 960)
            self.assertEqual(panel["summary"]["lost"], 0)
            if label != "varied_return":
                self.assertEqual((baseline["v5_hits"], extra["v5_hits"]), (72, 108))
                self.assertEqual(
                    (baseline["observed_receipts"], extra["observed_receipts"]),
                    (228, 246),
                )
            for row in panel["rows"]:
                if row["return_second"] >= 420:
                    self.assertEqual(row["one_read"].get("v5_hits", 0), 0)
                    self.assertEqual(row["gained"], 0)
        self.assertEqual(
            panels["varied_return"]["rows"][-1]["one_read"].get("extra_reads", 0), 0
        )
        for key in ("offer_reads", "attempts", "observed_receipts", "v5_hits"):
            self.assertEqual(
                panels["original"]["summary"]["dispatch"][key], original[key]
            )
