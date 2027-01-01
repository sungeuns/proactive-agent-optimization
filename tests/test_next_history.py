"""Synthetic controls for a next-start request and frozen source reconciliation."""

import json
import unittest
from collections import Counter
from datetime import date, timedelta

from optional import next_history as study

ZERO = date(2026, 1, 1)


def row(start=0, end=5, number="1", price=100):
    return study.Scan(
        number, ZERO + timedelta(days=start), ZERO + timedelta(days=end), price
    )


def panel(*trace, mode="base"):
    dates = [ZERO + timedelta(days=i) for i in range(len(trace))]
    tables = {
        d: {("a", "x"): offer} if offer is not study.MISSING else {}
        for d, offer in zip(dates, trace, strict=True)
    }
    out = study.summarize(dates, tables, mode)
    study.verify_panel(out, dates, mode)
    return out


class BareketTest(unittest.TestCase):
    def test_existing_same_day_and_extension_never_count(self):
        r = panel(row(), row(end=9), row(end=9))
        self.assertEqual(sum(r["first"].values()), 0)
        self.assertEqual(r["audit"]["old_extension"], 1)
        self.assertEqual(r["policies"]["all"]["full"]["empty_checks"], 2)
        self.assertEqual(r["policies"]["start"]["full"]["checks"], 0)

    def test_same_amount_reused_number_start_correction_is_ambiguous(self):
        r = panel(row(), row(start=1))
        self.assertEqual(r["first"]["reused_overlap"], 1)
        for arm in ("signature", "number", "price", "cross", "end"):
            self.assertEqual(r["policies"][arm]["full"]["miss"], 1)
        strict = panel(row(), row(start=1), mode="strict")
        self.assertEqual(strict["policies"]["start"]["2"]["wrong_if_price_only"], 1)
        self.assertEqual(strict["policies"]["separate"]["2"]["checks"], 0)

    def test_original_end_boundary_is_mode_dependent(self):
        old, new = row(end=1), row(start=1, number="2")
        self.assertEqual(study.label(old, new, False), "new_separate")
        self.assertEqual(study.label(old, new, True), "new_overlap")
        self.assertEqual(panel(old, new, mode="strict")["first"]["new_separate"], 1)

    def test_replacing_an_id_does_not_establish_a_start(self):
        r = panel(row(), row(number="2"), row(number="3", start=2, price=90))
        self.assertEqual(r["audit"]["seen_same_start_new_number"], 1)
        self.assertEqual(r["policies"]["number"]["1"]["miss"], 1)
        self.assertEqual(r["policies"]["number"]["2"]["first"], 1)
        self.assertEqual(r["policies"]["start"]["1"]["first"], 1)

    def test_registration_charged_and_no_payments_after_budget(self):
        r = panel(row(), row(), row(start=2), row(start=2))
        p = r["policies"]
        self.assertEqual(p["setup_start"]["1"]["public"], 1)
        self.assertEqual(p["setup_start"]["1"]["miss"], 1)
        self.assertEqual(p["setup_all"]["2"]["miss"], 1)
        self.assertEqual(p["all"]["2"]["first"], 1)
        self.assertEqual(p["start"]["1"]["public"], 3)
        self.assertEqual(p["setup_start"]["2"]["checks"], 2)

    def test_missing_and_conflicting_are_not_regular_price(self):
        r = panel(row(), study.MISSING, None, row(), row(start=4))
        self.assertEqual(r["audit"]["old_missing_then_back"], 1)
        self.assertEqual(r["audit"]["multiple"], 1)
        self.assertEqual(r["policies"]["cross"]["full"]["checks"], 0)
        self.assertEqual(r["policies"]["gap"]["full"]["wrong_if_price_only"], 1)

    def test_reduced_budget_may_restore_threshold_baseline(self):
        r = panel(
            row(price=101), row(start=1, price=96), row(start=1, price=95), mode="lower"
        )
        self.assertEqual(r["policies"]["cross"]["2"]["first"], 1)
        self.assertEqual(r["policies"]["start"]["2"]["first"], 1)

    def test_unseen_reads_cannot_update_eligibility(self):
        r = panel(row(), row(start=1), row(start=1), mode="skip")
        self.assertEqual(r["policies"]["start"]["2"]["late_same"], 1)
        other = panel(row(), row(start=1), row(start=2), mode="skip")
        self.assertEqual(other["policies"]["start"]["2"]["late_other"], 1)
        self.assertEqual(other["policies"]["cross"]["2"]["miss"], 1)

    def test_compressed_decisions_stop_only_on_verified_targets(self):
        d = study.decision([1, 2, 3], [2, 3], [row(), row(), row(2), row(2)], (1, 2, 3))
        t = study.tally(Counter({d: 5}), 3, 0, False)
        self.assertEqual((t["first"], t["checks"], t["public"]), (5, 10, 15))


class MexicanTest(unittest.TestCase):
    def test_losing_regular_records_does_not_lose_marker(self):
        path = [(0, 80, 100), (1, 80, 80), (2, 80, 100)]
        a, found, candidates = study.mx_path("a", path, "all")
        self.assertEqual((a["same_list"], a["lost"], found), (0, 1, 2))
        self.assertEqual(candidates["marker"], [2])
        self.assertEqual(candidates["regular"], [])
        self.assertEqual(candidates["cross"], [])

    def test_discounted_price_rise_is_not_regular(self):
        path = [(0, 80, 100), (1, 90, 100), (2, 80, 100)]
        _, found, candidates = study.mx_path("a", path, "none")
        self.assertIsNone(found)
        self.assertEqual(candidates["cross"], [2])
        self.assertEqual(candidates["marker"], [])

    def test_new_discount_can_become_eligible_later(self):
        path = [(0, 80, 100), (1, 100, 100), (2, 95, 100), (3, 79, 100)]
        a, found, c = study.mx_path("a", path, "none")
        self.assertEqual((a["same_list"], a["later_in_discount"], found), (1, 1, 3))
        self.assertEqual(c["regular"], c["marker"])

    def test_saved_results_and_corrupted_cost(self):
        report = json.loads(study.REPORT.read_bytes())
        study.verify(report)
        report["mx"]["windows"]["21"]["half"]["policies"]["marker"]["1"]["checks"] += 1
        with self.assertRaises(ValueError):
            study.verify(report)

    def test_missing_public_cart_budget_rejected(self):
        report = json.loads(study.REPORT.read_bytes())
        report["panels"]["2026-11-03"]["base"]["policies"]["setup_start"]["1"][
            "setup"
        ] = 0
        with self.assertRaises(ValueError):
            study.verify(report)


if __name__ == "__main__":
    unittest.main()
