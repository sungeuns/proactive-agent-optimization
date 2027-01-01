"""Compare exact new work, stale candidates, and instrumented SQLite activity."""

import hashlib
import sqlite3
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_relay_cost as c


class RelayCost(unittest.TestCase):
    def test_independent_oracle_and_two_delays(self):
        boards = [c.catalog(*edit) for edit in c.EDITS]
        limits = [c.caps(slot) for slot in range(1, 129)]
        self.assertEqual(len(boards), 21)
        self.assertTrue(all(len(row) == 10 for row in boards))
        self.assertEqual(
            sum(any(boards[0][k] <= v for k, v in caps.items()) for caps in limits), 32
        )
        events = c.oracle(boards, limits)
        self.assertEqual(
            set(events), {(3, "signal"), (3, "retry"), (9, "timer"), (15, "signal")}
        )
        self.assertEqual(events[3, "retry"], {(1, "COFFEE", 4)})
        self.assertEqual(events[9, "timer"], {(i, "TEA", 9) for i in range(9, 17)})
        self.assertEqual(len(events[3, "signal"]), 11)
        self.assertEqual(len(events[15, "signal"]), 20)
        self.assertEqual(len({slot for slot, _, _ in events[15, "signal"]}), 16)

    def test_actual_fresh_relay_preserves_slots_and_reconciles_pending(self):
        original_connect = sqlite3.connect
        measured, _ = c.run("fresh", follow_up=True)
        self.assertIs(sqlite3.connect, original_connect)
        saved = c.read()["fresh"]["counts"]
        self.assertEqual(measured, saved["fresh"])
        work = measured["phases"]["downstream"]
        self.assertEqual(work["fresh_origins"], 40)
        self.assertEqual(work["follows"], 36)
        self.assertEqual(work["device_rows"], 72)
        self.assertEqual(work["source_opens"] + work["device_opens"], 541)
        self.assertEqual(measured["final"]["outdated_rows"], 0)
        self.assertEqual(
            saved["relay"]["final"], {"pending_files": 16, "outdated_rows": 20}
        )
        self.assertEqual(saved["shared"]["phases"]["downstream"]["device_rows"], 2048)

    def test_initial_report_is_still_byte_identical(self):
        saved = c.read()
        self.assertEqual(
            hashlib.sha256(c.canonical(c.first(saved))).hexdigest(), c.FIRST_PIN
        )
        for mode in c.ARMS:
            phase = saved["counts"][mode]["phases"]["downstream"]
            self.assertEqual(phase["fresh_origins"], 40)
            self.assertEqual(phase["pending_rows"], 40 if mode == "relay" else 80)

    def test_verification_permits_remeasured_durations_but_not_count_drift(self):
        saved = c.read()
        replay = deepcopy(saved)
        for doc in (replay, replay["fresh"]):
            times = doc["timings"]
            for trial in times["trials"]:
                for row in trial["ns"].values():
                    for k in row:
                        row[k] *= 2
            for row in times["median_ns"].values():
                for k in row:
                    row[k] *= 2
        c.verify(saved, replay)
        counts = replay["fresh"]["counts"]["fresh"]["phases"]
        for k in ("timer", "downstream", "all"):
            counts[k]["device_rows"] += 1
        with self.assertRaises(ValueError):
            c.verify(saved, replay)

    def test_bad_aggregate_or_round_order_rejected(self):
        doc = c.read()
        doc["fresh"]["timings"]["trials"][0]["order"].reverse()
        with self.assertRaises(ValueError):
            c.validate(doc)
        with patch.object(c, "PIN", "0" * 64), self.assertRaises(ValueError):
            c.read()
        with patch.object(c, "FIRST_PIN", "0" * 64), self.assertRaises(ValueError):
            c.read()
        with patch.object(c, "PLAN_SHA", "0" * 64), self.assertRaises(ValueError):
            c.read()
