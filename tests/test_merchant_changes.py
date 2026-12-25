"""Focused invariants for the exploratory merchant-side comparison."""

import json
import unittest

from experiments import field, field_followup
from experiments import merchant_changes as study


class MerchantChanges(unittest.TestCase):
    def test_only_disclosure_and_lag_change(self):
        for c in field.histories("holdout", 13411, 75, 2):
            for disclose, current in study.ARMS.values():
                changed = study.apply(c, disclose, current)
                self.assertEqual(
                    changed._replace(quote_lag=c.quote_lag, revisions=c.revisions), c
                )
                self.assertEqual(changed.quote_lag, 0 if current else c.quote_lag)
                for a, b in zip(c.revisions, changed.revisions, strict=True):
                    self.assertEqual(b._replace(known=a.known), a)
                    self.assertEqual(b.known, disclose or a.known)
                self.assertEqual(field.oracle(c), field.oracle(changed))

    def test_paired_counts_and_budget(self):
        report = study.generate(count=50, merchants=2)
        self.assertEqual(report["n"], 300)
        for panel in (report["overall"], *report["scenarios"].values()):
            arms = panel["arms"]
            for arm in arms.values():
                self.assertLessEqual(arm["reads"], 4 * arm["n"])
                self.assertEqual(arm["requests"], arm["reads"] + arm["callbacks"])
                for key in ("n", "negative", "eligible", "callbacks", "received"):
                    self.assertEqual(arm[key], arms["baseline"][key])
            for a, b in study.PAIRS:
                pair = panel["pairs"][a + "_vs_" + b]
                for key, gain, loss in (
                    ("hits", "gained", "lost"),
                    ("timely", "timely_gained", "timely_lost"),
                    ("false_windows", "invalid_created", "invalid_prevented"),
                ):
                    self.assertEqual(
                        arms[a][key] - arms[b][key], pair[gain] - pair[loss]
                    )

    def test_original_followup_and_saved_breakdowns(self):
        report = json.loads(study.REPORT.read_text())
        prior = json.loads(field_followup.REPORT.read_text())
        self.assertEqual(report["seeds"], prior["seeds"])
        self.assertEqual(report["n"], 43200)
        self.assertEqual(len(report["scenarios"]), 13)
        for arm, metrics in report["overall"]["arms"].items():
            for key in field.Totals.fields:
                self.assertEqual(
                    metrics[key],
                    sum(s["arms"][arm][key] for s in report["scenarios"].values()),
                )
                if arm == "baseline":
                    self.assertEqual(
                        metrics[key], prior["caps"]["4"]["policies"]["adaptive"][key]
                    )
        self.assertEqual(
            report["scenarios"]["restock"]["pairs"]["both_vs_baseline"]["lost"], 2
        )
        self.assertEqual(
            report["scenarios"]["correction"]["arms"]["both"]["invalid"], 62
        )
