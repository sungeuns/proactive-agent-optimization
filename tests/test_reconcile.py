"""Synthetic checks for links between assignment, observation and evaluation."""

import json
import unittest

from pilot.import_logs import FIELDS, InvalidLedger
from pilot.paired import compare
from pilot.plan import SCREENS, plan, template
from pilot.reconcile import ledger, reconcile


def fixture(stage="pilot"):
    gates = template(stage, 42)
    if stage == "expanded":
        gates["pilot_reviewed"] = True
    for slot in gates["slots"].values():
        slot.update(participant_opt_in=True, benchmark_permitted=True)
        for state in slot["arms"].values():
            state.update(support_confirmed=True, **dict.fromkeys(SCREENS, "passed"))
    study = plan(stage, 42, gates)
    rows = []
    for case in study["cases"]:
        row = dict.fromkeys(FIELDS, "")
        for key in ("platform", "arm", "pair_id", "intent", "run_id"):
            row[key] = case[key]
        row.update(
            consent_mode=row["intent"],
            sku="Q",
            region="private-region",
            version="v1",
            truth_start_utc="2030-02-01T00:00:00Z",
            truth_end_utc="2030-02-01T00:45:00Z",
            expected_total_krw="700000",
            evidence_status="silent",
            stock="true",
            qualifies="true",
            notes_code="private-note",
        )
        if row["arm"] == "C" and row["intent"] == "watch":
            receive(row)
        rows.append(row)
    return study, gates, rows


def receive(row, minute=3):
    row.update(
        evidence_status="received",
        observed_total_krw="700000",
        observed_sku="Q",
        received_at_utc=f"2030-02-01T00:{minute:02d}:00Z",
    )


def watch(rows, arm):
    return next(r for r in rows if r["arm"] == arm and r["intent"] == "watch")


class ReconcileTests(unittest.TestCase):
    def test_markup_pair_uses_assigned_arms_and_checks_all_routes(self):
        study, gates, rows = fixture()
        receive(watch(rows, "B"))
        watch(rows, "A")["read_count"] = "2"
        watch(rows, "B")["read_count"] = "2"
        report = reconcile(study, gates, ledger(rows), "AB")
        self.assertEqual(report["contrast"], "AB")
        self.assertEqual(report["watch_pairs"]["both_reported"], 1)
        self.assertFalse(report["review_required"])
        self.assertEqual(
            report["comparisons"]["P01"]["before_expiry"]["B_minus_A_pp"], 100
        )
        primary = reconcile(study, gates, ledger(rows))["comparisons"]["P01"]
        self.assertEqual(primary["before_expiry"]["C_minus_B_pp"], 0)
        other = next(r for r in rows if r["arm"] == "C" and r["intent"] == "interest")
        receive(other)
        stopped = reconcile(study, gates, ledger(rows), "AB")
        self.assertTrue(stopped["stop_and_investigate"])
        self.assertFalse(stopped["comparisons"])

    def test_markup_read_count_mismatch_requires_review_without_dropping_pairs(self):
        study, gates, rows = fixture()
        watch(rows, "B")["read_count"] = "2"
        for count, field in (("", "unknown"), ("3", "unequal")):
            watch(rows, "A")["read_count"] = count
            result = reconcile(study, gates, ledger(rows), "AB")
            self.assertTrue(result["review_required"])
            self.assertFalse(result["stop_and_investigate"])
            pair = result["comparisons"]["P01"]
            self.assertEqual(pair["eligible_pair_read_counts"][field], 1)
            self.assertEqual(pair["before_expiry"]["complete_pairs"], 1)

    def test_markup_flow_tracks_joint_eligibility_and_missing_assignment(self):
        study, gates, rows = fixture()
        trimmed = [r for r in rows if r["arm"] == "C" or r["intent"] != "watch"]
        missing = reconcile(study, gates, ledger(trimmed), "AB")
        self.assertEqual(missing["watch_pairs"]["both_missing"], 1)
        self.assertFalse(missing["comparisons"])
        gates["slots"]["P01"]["arms"]["A"]["support_confirmed"] = False
        study = plan("pilot", 42, gates)
        remaining = [r for r in rows if r["arm"] != "A"]
        disabled = reconcile(study, gates, ledger(remaining), "AB")
        self.assertEqual(disabled["watch_pairs"]["not_jointly_enabled"], 1)
        self.assertFalse(disabled["comparisons"])
        self.assertFalse(reconcile(study, gates, ledger(remaining))["review_required"])

    def test_two_stages_independent_platform_effects(self):
        for stage, n, slots, pairs in (("pilot", 9, 1, 1), ("expanded", 375, 5, 25)):
            study, gates, rows = fixture(stage)
            res = reconcile(study, gates, ledger(rows[::-1]))
            self.assertEqual(res["coverage"]["reported_enabled"], n)
            self.assertEqual(res["watch_pairs"]["both_reported"], pairs)
            self.assertEqual(len(res["comparisons"]), slots)
            for result in res["comparisons"].values():
                self.assertEqual(result["before_expiry"]["C_minus_B_pp"], 100)
                self.assertEqual(result["pairs"], pairs // slots)
            self.assertFalse(res["review_required"])
            self.assertNotIn("private-", json.dumps(res))
            self.assertNotIn(rows[0]["pair_id"], json.dumps(res))

    def test_whole_missing_pair_was_invisible_to_ledger_only(self):
        study, gates, rows = fixture("expanded")
        pair = watch(rows, "B")["pair_id"]
        trimmed = [
            r for r in rows if r["pair_id"] != pair or r["arm"] not in ("B", "C")
        ]
        subset = [
            r
            for r in trimmed
            if r["platform"] == watch(rows, "B")["platform"]
            and r["intent"] == "watch"
            and r["arm"] in ("B", "C")
        ]
        self.assertEqual(compare(ledger(subset))["pairs"], 4)
        result = reconcile(study, gates, ledger(trimmed))
        self.assertEqual(result["coverage"]["missing_enabled"], 2)
        self.assertEqual(result["watch_pairs"]["both_missing"], 1)
        self.assertFalse(result["comparisons"])
        trimmed.append(watch(rows, "C"))
        self.assertEqual(
            reconcile(study, gates, ledger(trimmed))["watch_pairs"]["one_missing"], 1
        )

    def test_partial_activation_does_not_relabel_disabled_as_missing(self):
        _, gates, rows = fixture()
        gates["slots"]["P01"]["arms"]["A"]["support_confirmed"] = False
        frozen = plan("pilot", 42, gates)
        approved = [r for r in rows if r["arm"] != "A"]
        result = reconcile(frozen, gates, ledger(approved))
        self.assertEqual(result["coverage"]["disabled"], 3)
        self.assertEqual(result["coverage"]["missing_enabled"], 0)
        self.assertFalse(result["review_required"])
        bad = reconcile(frozen, gates, ledger(rows))
        self.assertTrue(bad["stop_and_investigate"])
        self.assertEqual(bad["coverage"]["reported_disabled"], 3)
        self.assertFalse(bad["comparisons"])

    def test_empty_unsupported_and_unknown_are_distinct(self):
        frozen, gates, rows = fixture()
        empty = reconcile(frozen, gates, ledger([]))
        self.assertEqual(empty["coverage"]["missing_enabled"], 9)
        self.assertTrue(empty["review_required"])
        unsupported = reconcile(
            frozen,
            gates,
            ledger(
                [
                    dict(
                        rows[0],
                        evidence_status="unsupported",
                        received_at_utc="",
                        observed_total_krw="",
                        observed_sku="",
                    )
                ]
            ),
        )
        self.assertEqual(unsupported["coverage"]["unsupported"], 1)
        self.assertIsNone(unsupported["all_supported_windows"])
        watch(rows, "B")["evidence_status"] = "unknown"
        missing = reconcile(frozen, gates, ledger(rows))
        self.assertTrue(missing["review_required"])
        score = missing["comparisons"]["P01"]["before_expiry"]
        self.assertIsNone(score["C_minus_B_pp"])
        self.assertEqual(score["missingness_bounds_pp"], [0, 100])

    def test_revoke_and_no_consent_apply_to_other_arms_too(self):
        frozen, gates, rows = fixture()
        watch(rows, "C").update(
            consent_mode="revoked", revoked_at_utc="2030-02-01T00:00:00Z"
        )
        browse = next(r for r in rows if r["arm"] == "A" and r["intent"] == "browse")
        receive(browse)
        result = reconcile(frozen, gates, ledger(rows))
        self.assertEqual(result["safety"]["permission_violations"], 2)
        self.assertEqual(result["safety"]["revoked_windows"], 1)
        self.assertTrue(result["stop_and_investigate"])
        self.assertFalse(result["comparisons"])

    def test_send_after_stop_without_device_evidence(self):
        frozen, gates, rows = fixture()
        watch(rows, "B").update(
            consent_mode="revoked",
            revoked_at_utc="2030-02-01T00:00:00Z",
            sent_at_utc="2030-02-01T00:01:00Z",
            evidence_status="unknown",
        )
        res = reconcile(frozen, gates, ledger(rows))
        self.assertEqual(res["safety"]["unapproved_send_records"], 1)
        self.assertEqual(res["safety"]["permission_violations"], 0)
        self.assertTrue(res["stop_and_investigate"])

    def test_duplicate_receipt_counts_once_and_flags_review(self):
        frozen, gates, rows = fixture()
        second = dict(watch(rows, "C"))
        receive(second, 5)
        rows.append(second)
        result = reconcile(frozen, gates, ledger(rows))
        self.assertEqual(result["coverage"]["reported_enabled"], 9)
        self.assertEqual(result["all_supported_windows"]["duplicate"], 1)
        self.assertTrue(result["review_required"])

    def test_wrong_identifiers_intent_version_and_unauthorized_modes(self):
        frozen, gates, rows = fixture()
        for key in (
            "run_id",
            "pair_id",
            "platform",
            "intent",
            "arm",
            "consent_mode",
            "version",
        ):
            with self.subTest(key=key), self.assertRaises(InvalidLedger) as err:
                reconcile(
                    frozen,
                    gates,
                    ledger([dict(rows[0], **{key: "private-X"}), *rows[1:]]),
                )
            self.assertNotIn("private", str(err.exception))

    def test_changed_plan_order_or_gate(self):
        study, gates, rows = fixture()
        with self.assertRaises(InvalidLedger):
            reconcile(dict(study, cases=study["cases"][::-1]), gates, ledger(rows))
        gates["slots"]["P01"]["participant_opt_in"] = False
        with self.assertRaises(InvalidLedger):
            reconcile(study, gates, ledger(rows))

    def test_wrong_offer_or_timing(self):
        study, gates, rows = fixture()
        b = watch(rows, "B")
        b.update(sku="other")
        self.assertFalse(reconcile(study, gates, ledger(rows))["comparisons"])
        b.update(
            sku="Q",
            truth_start_utc="2030-02-01T01:00:00Z",
            truth_end_utc="2030-02-01T01:45:00Z",
        )
        with self.assertRaises(InvalidLedger):
            reconcile(study, gates, ledger(rows))
