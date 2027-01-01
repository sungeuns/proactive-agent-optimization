"""Temporary SQLite only. No browser, account, remote inbox or notifications."""

import copy
import os
import unittest
from tempfile import TemporaryDirectory

from optional import catch_renew_cursor as study
from tools import offerwatch_renew_cursor as db


class CursorTests(unittest.TestCase):
    def setUp(self):
        self.f = study.Input("partial")

    def test_all_originals_and_known_gap(self):
        for name in study.GROUPS:
            f = study.Input(name)
            ref = study.verify()["groups"][name]
            self.assertEqual(study.controls(f), ref["controls"])
            self.assertEqual(study.unresponsive(f), ref["failures"])
            self.assertEqual(study.delays(f), ref["delay"])

    def test_early_amendment_survives_opening_a_new_cursor(self):
        f = self.f
        with study.session(f) as c:
            self.assertEqual(c.receive(f.patch, f.at), "stored")
            self.assertEqual(c.post(f.at, consent=True), "waiting")
            c = db.Cursor(c.folder, f.group)
            self.assertEqual(c.receive(f.first, f.at), "old")
            self.assertEqual(c.receive(f.patch, f.at), "duplicate")
            self.assertEqual(c.receive(f.base, f.at), "stored")
            self.assertEqual(c.post(f.at, consent=True), "stored")
            self.assertEqual(c.post(f.at + 1, consent=True), "closed")
            self.assertEqual(study.grade(c, f), [[5, 0, 0, 0], [5, 0, 0, 0]])

    def test_response_loss_never_confirms_without_authority(self):
        f = self.f
        with study.session(f) as c:
            study.both(c, f)
            self.assertEqual(c.post(f.at, consent=True, lose_reply=True), "uncertain")
            prior = c.receipts()
            self.assertEqual(c.post(f.end, consent=True), "uncertain")
            self.assertEqual(c.post(f.end, consent=True, readback=True), "proven")
            self.assertEqual(c.receipts(), prior)
            self.assertEqual(len(prior), 2)

    def test_unresolved_blocks_new_page_and_wrong_inbox(self):
        f = self.f
        with study.session(f) as c, study.session(f) as other:
            study.both(c, f)
            self.assertEqual(c.post(f.at, consent=True, available=False), "unavailable")
            page = copy.deepcopy(f.base)
            page[1] += 1
            self.assertEqual(c.receive(page, f.at), "uncertain")
            old = c.folder / db.INBOX
            os.replace(other.folder / db.INBOX, old)
            with self.assertRaises(ValueError):
                c.post(f.at, consent=True, readback=True)
            self.assertIsNotNone(c.inspect()["intent"])

    def test_scope_clock_consent_and_expiry(self):
        f = self.f
        with study.session(f) as c:
            study.both(c, f)
            with self.assertRaises(ValueError):
                db.Cursor(c.folder, "other").inspect()
            for t, consent in ((f.at - 1, True), (f.at, 1), (f.at, False)):
                with self.assertRaises(ValueError):
                    c.post(t, consent=consent)
            self.assertEqual(c.post(f.end, consent=True), "expired")
            self.assertEqual(len(c.receipts()), 1)
            c.revoke(f.end)
            with self.assertRaises(ValueError):
                c.post(f.end, consent=True)

    def test_partial_batch_cannot_open_a_second_receipt(self):
        f = self.f
        with study.session(f) as c:
            c.receive(f.base, f.btime)
            self.assertEqual(c.post(f.btime, consent=True), "waiting")
            self.assertEqual(c.post(f.btime, consent=True, partial=True), "stored")
            c.receive(f.patch, f.at)
            self.assertEqual(c.post(f.at, consent=True), "closed")
            self.assertEqual(study.grade(c, f)[1], [2, 3, 0, 0])

    def test_rollback_conflict_and_noncanonical_pair(self):
        f = self.f
        for kind in ("backwards", "amount", "order", "end", "base"):
            with self.subTest(kind=kind), study.session(f) as c:
                study.both(c, f)
                packet = copy.deepcopy(f.patch)
                if kind == "backwards":
                    packet[-1][0][1] -= 1
                if kind == "amount":
                    packet[-1][0][2] -= 1
                if kind == "order":
                    packet[-1].reverse()
                if kind == "end":
                    packet[2] += 1
                if kind == "base":
                    packet = copy.deepcopy(f.base)
                    packet[-1][0][1] += 1
                self.assertEqual(c.receive(packet, f.at), "conflict")
                self.assertEqual(c.post(f.at, consent=True), "conflict")
        with study.session(f) as c:
            old = copy.deepcopy(f.base)
            old[-1][5][3] -= 1
            self.assertEqual(c.receive(old, f.btime), "conflict")
        for value in (False, -1, None, 1e3, f.end + 1):
            packet = copy.deepcopy(f.patch)
            packet[-1][0][1] = value
            with self.assertRaises(ValueError):
                db.validate(packet)

    def test_deadline_applies_even_if_only_receipt_is_missing(self):
        f = self.f
        with study.session(f) as c:
            study.both(c, f)
            c.post(f.end - 1, consent=True, available=False)
            self.assertEqual(c.post(f.end, consent=True, readback=True), "expired")
            self.assertEqual(len(c.receipts()), 1)

    def test_overlapping_revisions_and_old_proof(self):
        # Synthetic overlapping windows, unlike the two nonoverlapping recordings.
        with TemporaryDirectory() as folder:
            c = db.create(folder, "demo", ["P"], 1)
            for rev, stamp, status in (
                (5, 2, "stored"),
                (9, 2, "empty"),
                (12, 11, "stored"),
            ):
                c.receive(["obs1", rev, 20, [], [["P", 10, 30, stamp, 15]]], rev)
                self.assertEqual(c.post(rev, consent=True), status)
            self.assertEqual(
                c.receive(["obs1", 7, 21, [], [["P", 8, 30, 6, 12]]], 13), "old"
            )
            self.assertEqual(len(c.receipts()), 2)

    def test_reject_ambiguous_amendment_before_acceptance(self):
        f = self.f
        for kind in ("order", "short", "wrong_end", "backward"):
            with self.subTest(kind=kind), study.session(f) as c:
                packet = copy.deepcopy(f.patch)
                if kind == "order":
                    packet[-1].reverse()
                if kind == "short":
                    packet[-1].pop()
                if kind == "wrong_end":
                    packet[2] += 1
                if kind == "backward":
                    packet[-1][0][1] = 1
                self.assertEqual(c.receive(packet, f.at), "stored")
                self.assertEqual(c.receive(f.base, f.at), "conflict")
                self.assertEqual(c.post(f.at, consent=True), "conflict")

    def test_audit_flags_changed_outcomes(self):
        data = study.verify()
        data["groups"]["partial"]["stops"]["intent:after"][1][3] = 5
        with self.assertRaises(ValueError):
            study.audit(data)

    def test_expired_new_revision_prevents_fallback_to_previous_window(self):
        with TemporaryDirectory() as folder:
            c = db.create(folder, "demo", ["P"], 1)
            old = ["obs1", 5, 25, [], [["P", 10, 30, 3, 15]]]
            new = ["obs1", 9, 15, [], [["P", 12, 30, 8, 15]]]
            self.assertEqual(c.receive(old, 6), "stored")
            self.assertEqual(c.receive(new, 15), "expired")
            self.assertEqual(c.receive(old, 16), "old")
            self.assertEqual(c.post(17, consent=True), "expired")
            self.assertEqual(c.receipts(), [])
