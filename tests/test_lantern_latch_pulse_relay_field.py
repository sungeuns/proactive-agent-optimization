"""Check local wake attempts, receipt gating and exact per-station controls."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_relay_field as r

S, E = r.START, r.END


def station(minutes, prices, *, missing=()):
    doc = r.empty()
    times = [S + m * 60 for m in minutes]
    with patch.object(r.wake, "omit", side_effect=lambda token: token in missing):
        r.replay_station(doc, "X", times, prices)
    return doc


def count(doc, policy, mode="individual", minutes=5):
    return doc["minutes"][str(minutes)][mode][policy]["relay"]


class Relay(unittest.TestCase):
    def test_repeat_always_attempts_both_even_when_checks_overlap(self):
        row = dict.fromkeys(r.HINTS, 0)
        noon = r.NOON[0]
        visits = r.schedule(row, "X", [noon - 600, noon - 300], "repeat", "all", 5)
        self.assertEqual(
            row,
            {
                "events": 2,
                "attempts": 4,
                "lost": 0,
                "late": 0,
                "delivered": 4,
                "merged": 2,
                "extra": 2,
            },
        )
        self.assertEqual(visits[:3], [noon - 300, noon, noon + 300])
        self.assertEqual(len(visits), len(r.NOON) + 2)

    def test_repeat_at_end_is_counted_even_after_close(self):
        row = dict.fromkeys(r.HINTS, 0)
        visits = r.schedule(row, "X", [E - 300], "repeat", "all", 5)
        self.assertEqual(tuple(visits), r.NOON)
        self.assertEqual((row["attempts"], row["late"], row["merged"]), (2, 1, 1))

    def test_public_updates_are_complete_even_if_every_hint_is_lost(self):
        doc = station([0, 1, 2, 3, 4, 5], [120, 115, 100, 100, 99, 101], missing={"X"})
        self.assertEqual(
            doc["support"],
            {
                "stations": 1,
                "public_updates": 5,
                "public_changes": 4,
                "drops": 3,
                "episodes": 1,
            },
        )
        for k, attempts in (
            ("drops", 3),
            ("crossing", 1),
            ("repeat", 2),
            ("conditional", 1),
        ):
            row = count(doc, k, mode="station")
            self.assertEqual(
                (row["attempts"], row["lost"], row["delivered"]),
                (attempts, attempts, 0),
            )
            self.assertEqual(row["visits"], len(r.NOON))
            self.assertEqual(row["ended"], 1)

    def test_conditional_second_attempt_depends_on_first_receipt_and_loss_key(self):
        t = S + 60
        first = f"X:{t}"
        second = first + ":2"
        for lost, attempts, delivered in (
            (set(), 1, 1),
            ({first}, 2, 1),
            ({first, second}, 2, 0),
        ):
            doc = station([0, 1, 20], [120, 100, 110], missing=lost)
            row = count(doc, "conditional")
            self.assertEqual((row["attempts"], row["retry"]), (attempts, attempts - 1))
            self.assertEqual((row["delivered"], row["active"]), (delivered, delivered))
            self.assertEqual(count(doc, "repeat")["attempts"], 2)
            if lost:
                self.assertEqual(count(doc, "conditional", mode="message")["lost"], 2)
                self.assertEqual(count(doc, "conditional", mode="message")["active"], 0)

    def test_retry_at_first_due_plus_five_minutes_and_no_future_lookahead(self):
        for delay in r.MINUTES:
            retry = 1 + delay + 5
            for end, expected in ((retry, 0), (retry + 1, 1)):
                doc = station([0, 1, end], [120, 100, 110], missing={f"X:{S + 60}"})
                row = count(doc, "conditional", minutes=delay)
                self.assertEqual((row["retry"], row["active"]), (expected, expected))

    def test_next_episode_does_not_revive_old_retry(self):
        doc = station(
            [0, 1, 8, 9, 12], [120, 100, 101, 99, 108], missing={f"X:{S + 60}"}
        )
        row = count(doc, "conditional")
        self.assertEqual((row["events"], row["attempts"], row["retry"]), (2, 2, 0))
        self.assertEqual(row["ended"], 2)
        # A blind retry at minute 11 instead observes the later discount.
        self.assertEqual(count(doc, "repeat")["active"], 1)

    def test_noon_suppresses_retry_at_both_boundaries(self):
        for start in (710, 716, 720):
            doc = station([0, start], [120, 100], missing={f"X:{S + start * 60}"})
            row = count(doc, "conditional")
            self.assertEqual((row["active"], row["attempts"], row["retry"]), (1, 1, 0))

    def test_delayed_out_of_budget_drop_can_catch_a_different_episode(self):
        # Equal losses for drops and crossings in the archive need not generalize.
        doc = station([0, 1, 50, 70], [120, 115, 99, 110])
        self.assertEqual(count(doc, "drops", minutes=60)["active"], 1)
        self.assertEqual(count(doc, "crossing", minutes=60)["active"], 0)

    def test_controls_and_saved_results_for_every_station(self):
        doc = r.read()
        for modes in doc["minutes"].values():
            for policies in modes.values():
                for rows in policies.values():
                    self.assertEqual(rows["matched_stations"], 3256)
                    self.assertEqual(rows["relay"]["visits"], rows["uniform"]["visits"])
        arm = doc["minutes"]["5"]["individual"]["conditional"]
        self.assertEqual(arm["checks_saved_vs_drops"], 46276)
        self.assertEqual(arm["relay"]["attempts"], 10249)
        self.assertEqual((arm["relay"]["ended"], arm["uniform"]["ended"]), (12, 630))

    def test_changed_control_attempts_or_old_results_are_rejected(self):
        saved = r.read()
        for policy, field in (
            ("conditional", "retry"),
            ("repeat", "attempts"),
            ("drops", "no_update"),
        ):
            doc = deepcopy(saved)
            doc["minutes"]["5"]["individual"][policy]["relay"][field] += 1
            with self.assertRaises(ValueError):
                r.validate(doc)
        doc = deepcopy(saved)
        doc["minutes"]["60"]["message"]["conditional"]["uniform"]["visits"] -= 1
        with self.assertRaises(ValueError):
            r.validate(doc)
        for pin in ("PIN", "ORIGINAL_PIN", "PLAN_SHA"):
            with patch.object(r, pin, "0" * 64), self.assertRaises(ValueError):
                r.read()
