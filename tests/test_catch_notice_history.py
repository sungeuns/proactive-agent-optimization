"""Offline controls for branch-bound histories, missed deltas and deadline changes."""

import copy
import itertools
import json
import unittest
from collections import Counter
from datetime import date

from optional import catch_notice_history as study

A = [1, 1, 1, 9, 1]
B = [1, 1, 1, 7, 1]
C = [2, 1, 1, 9, 2]


def measure(path, mode, lost=0, offsets=None):
    dates = list(range(len(path))) if offsets is None else offsets
    return study.score([[[path, 1]]], dates, mode, lost)


class Examples(unittest.TestCase):
    def test_same_price_shorter_deadline(self):
        path = [A, B, B]
        for mode in ("prices", "prices_due"):
            c = measure(path, mode)
            self.assertEqual(c["earlier"], 1)
            self.assertEqual(c["only_end"], 1)
            self.assertEqual(c["missed_end"], 1)
            self.assertEqual(c["mismatch"], 2)
        c = measure(path, "changes")
        self.assertEqual((c["details"], c["signals"], c["mismatch"]), (1, 2, 0))

    def test_expiry_uses_calendar_not_edition(self):
        path = [[1, 1, 1, 5, 1], [1, 1, 1, 9, 1], [1, 1, 1, 9, 1]]
        report = measure(path, "prices_due", offsets=[0, 3, 5])
        self.assertEqual(
            (report["details"], report["mismatch"], report["final"]), (1, 1, 0)
        )

    def test_omitted_field_and_full_list_lower_bound(self):
        edit = [1, 1, 1, 9, 2]
        other = [1, 2, 1, 9, 2]
        restart = [1, 2, 2, 9, 2]
        path = [A, edit, other, restart]
        self.assertEqual(measure(path, "prices")["mismatch"], 2)
        self.assertEqual(measure(path, "changes")["details"], 2)
        self.assertEqual(measure(path, "record")["details"], 3)
        listing = measure(path, "full_list")
        self.assertEqual(
            (listing["lists"], listing["details"], listing["mismatch"]), (3, 0, 0)
        )

    def test_unknown_and_absent_branch(self):
        c = measure([A, "branch", "none", "none", "many", A], "changes")
        self.assertEqual((c["none"], c["many"], c["branch_absent"]), (2, 1, 1))
        self.assertEqual((c["visits"], c["details"], c["mismatch"]), (4, 3, 0))
        # Branch publication missing in the fault slot creates no phantom gap request.
        c = measure([A, "branch", B], "recover", lost=1)
        self.assertEqual((c["extra_signals"], c["lost_signals"]), (0, 0))

    def test_replay_union_deduplicates_and_cannot_restore_history(self):
        path = [A, B, "branch", C, C]
        c = measure(path, "recover", lost=1)
        self.assertEqual((c["signals"], c["extra_signals"], c["signal_ids"]), (2, 1, 2))
        self.assertEqual((c["details"], c["during"], c["following"]), (1, 1, 0))
        # The very last missing update has no next edition in the experiment.
        c = measure([A, A, B], "recover", lost=2)
        self.assertEqual((c["final"], c["extra_signals"]), (1, 0))

    def test_silent_gap_vs_periodic_and_next_version(self):
        path = [A, B, B, B, B]
        for rule, values in [
            ("changes", (1, 3, 1, 0)),
            ("changes_check", (1, 1, 0, 1)),
            ("recover", (1, 0, 0, 1)),
        ]:
            c = measure(path, rule, lost=1)
            self.assertEqual(
                (c["during"], c["following"], c["final"], c["details"]), values
            )
        c = measure([A, A, A, B], "changes_check", lost=3)
        self.assertEqual((c["during"], c["details"], c["final"]), (0, 1, 0))

    def test_branch_local_partition_and_no_later_enrollment(self):
        panel = study.panel
        day = date(2026, 11, 27)
        offer = panel.archive.a.c.Offer(day, day + study.prior.DAY * 9, b"old")
        price = {2500: {("id", offer)}}
        stores = {"a", "b"}
        rates = {(store, str(i)): price for store in stores for i in range(101)}
        pre = panel.Snapshot(day, stores, rates)
        post = panel.Snapshot(
            day + study.prior.DAY, stores, rates | {("a", "new"): price}
        )
        groups = study.enroll([pre, post])
        self.assertEqual(sorted(sum(n for _, n in g) for g in groups), [1, 1, 100, 100])
        self.assertEqual(study.score(groups, [0, 1], "changes")["details"], 0)

    def test_malformed_relative_dates_and_branch_masks(self):
        for group in (
            [[[A, B], 101]],
            [[[A, B], True]],
            [[[A, "branch"], 1], [[A, B], 1]],
            [[[A, [1, 1, 1, 1, 1]], 1]],
        ):
            with self.assertRaises(ValueError):
                study.validate([group], [0, 1])


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(study.FILE.read_bytes())
        cls.summary = study.verify(cls.doc)

    def test_independent_changes_and_current_read_counts(self):
        for label, groups in self.doc["evidence"].items():
            oracle = Counter()
            for group in groups:
                changed_days = set()
                for rows, n in group:
                    visible = [(j, v) for j, v in enumerate(rows) if v != "branch"]
                    for (_, a), (day, b) in itertools.pairwise(visible):
                        oracle["items"] += n
                        if a[:4] != b[:4]:
                            oracle["details"] += n
                            changed_days.add(day)
                        if (
                            isinstance(a, list)
                            and isinstance(b, list)
                            and a[0] == b[0]
                            and a[3] != b[3]
                        ):
                            oracle["price_same_new_end"] += n
                            if a[:3] == b[:3] and a[4] == b[4]:
                                oracle["only_end"] += n
                oracle["batches"] += len(changed_days)
            scores = self.summary[label]["normal"]
            for key, n in oracle.items():
                self.assertEqual(scores["changes"][key], n)
            for rule in (
                "all",
                "full_list",
                "changes",
                "record",
                "changes_check",
                "recover",
            ):
                self.assertEqual(scores[rule]["mismatch"], 0)
            self.assertEqual(scores["full_list"]["details"], 0)
            self.assertEqual(scores["all"]["details"], oracle["items"])
            self.assertEqual(
                scores["prices"]["missed_end"], oracle["price_same_new_end"]
            )

    def test_every_fault_location(self):
        for result in self.summary.values():
            clean = result["normal"]["changes"]
            faults = result["faults"]
            delayed = faults["recover"]
            for i, row in enumerate(delayed):
                plain = faults["changes"][i]
                periodic = faults["changes_check"][i]
                self.assertEqual(row["during"], plain["during"])
                self.assertEqual(row["following"], 0)
                self.assertEqual(row["visits"], clean["visits"])
                self.assertEqual(row["signals"] + row["lost_signals"], row["visits"])
                self.assertEqual(
                    plain["mismatch"], plain["during"] + plain["following"]
                )
                self.assertEqual(plain["details"] + plain["during"], clean["details"])
                self.assertEqual(periodic["final"], 0)
                if i + 1 < len(delayed):
                    self.assertEqual(row["extra_signals"], row["lost_signals"])
                    self.assertEqual(row["signal_ids"], clean["signal_ids"])
                    self.assertEqual(row["final"], 0)
                else:
                    self.assertEqual(row["extra_signals"], 0)
                    self.assertEqual(row["final"], plain["during"])

    def test_archive_controls(self):
        def value(label, mode, key):
            return self.summary[label]["normal"][mode][key]

        self.assertEqual(
            sum(value(k, "changes", "details") for k in study.BLOCKS), 52152
        )
        self.assertEqual(
            sum(value(k, "changes", "items") for k in study.BLOCKS), 547879
        )
        self.assertEqual(value("dec2", "changes", "only_end"), 223)
        self.assertEqual(value("netiv_nov", "prices_due", "missed_end"), 454)
        self.assertEqual(value("netiv_dec", "prices", "mismatch"), 0)

    def test_post_hoc_end_only_changes(self):
        changes = Counter()
        for group in self.doc["evidence"]["dec2"]:
            for rows, n in group:
                for step, (a, b) in enumerate(itertools.pairwise(rows), 1):
                    if not isinstance(a, list) or not isinstance(b, list):
                        continue
                    if a[:3] == b[:3] and a[4] == b[4] and a[3] != b[3]:
                        changes[step, b[3] - a[3]] += n
        self.assertEqual(changes, {(1, -28): 223})

    def test_reject_altered_archive(self):
        for field in ("sources", "evidence", "summary"):
            doc = copy.copy(self.doc)
            doc[field] = {}
            with self.subTest(field=field), self.assertRaises(ValueError):
                study.verify(doc)
