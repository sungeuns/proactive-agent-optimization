"""Small recoveries with known re-entry, expiration and budget outcomes."""

import json
import unittest

from optional import bell_history as b
from optional import bell_recover as r

H = r.H


def history(*rows):
    return b.Window(
        (0, *(t * H for t, _ in rows)),
        (140, *(p for _, p in rows)),
        tuple(b.Signal(t * H, p, True, 99) for t, p in rows),
    )


def score(w, events, ttl=48 * H):
    out = r.simulate(w, 120, b.episodes(w, 120), events, ttl)
    return dict(zip(r.FIELDS, out, strict=True))


class RecoveryTests(unittest.TestCase):
    def test_missed_exit_restored_only_before_next_entry(self):
        w = history((1, 110), (3, 130), (8, 100))
        first = (H + 600, 0, H, 110)
        second = (8 * H + 600, 0, 8 * H, 100)
        self.assertEqual(score(w, [first, second])["alerts"], 1)
        for kind in (1, 2):
            quote = (6 * H + 600, kind, 3 * H, 130)
            row = score(w, [first, quote, second])
            self.assertEqual((row["both"], row["carts"], row["extra_exits"]), (1, 4, 1))
        row = score(w, [first, (8 * H, 1, 3 * H, 130), second])
        self.assertEqual((row["both"], row["same"]), (0, 1))

    def test_direct_recovery_spends_budget_while_price_is_still_low(self):
        w = history((1, 110), (7, 130), (9, 120))
        tape = [(s.time + 600, 0, s.time, s.amount) for s in w.pulses]
        self.assertEqual(score(w, tape)["both"], 1)
        tape.insert(1, (6 * H + 600, 2, 0, 0))
        self.assertEqual(score(w, tape)["both"], 0)
        tape[1] = (6 * H + 600, 1, H, 110)
        self.assertEqual(score(w, tape)["both"], 1)
        self.assertEqual(score(w, tape)["duplicates"], 1)

    def test_no_renewal_and_stale_during_confirmation(self):
        w = history((1, 110))
        for delta, failed, expired, first in (
            (0, 0, 1, 0),
            (-15, 1, 0, 0),
            (-16, 0, 0, 1),
        ):
            row = score(w, [(13 * H + delta, 1, H, 110)], 12 * H)
            self.assertEqual(
                (row["failed"], row["expired"], row["first"]), (failed, expired, first)
            )
        self.assertEqual(score(w, [(6 * H, 2, 0, 0)])["carts"], 1)

    def test_actual_ninety_second_limit_rejects_ten_minute_delivery(self):
        w = history((1, 110), (7, 130), (9, 120))
        tape = [(s.time + 600, 0, s.time, s.amount) for s in w.pulses]
        row = score(w, tape, ttl=90)
        self.assertEqual((row["alerts"], row["expired"], row["carts"]), (0, 3, 1))

    def test_replay_slots_skip_unavailable_and_expired(self):
        w = history((1, 110), (7, 0), (18, 105))
        slots = r.schedule(w, "a")
        self.assertEqual(
            [(t, s.time) for t, s, _ in slots],
            [(6 * H, H)] + [(h * H, 18 * H) for h in range(24, 66, 6)],
        )
        self.assertEqual(slots, r.schedule(w, "a"))

    def test_simulated_network_also_affects_repeats(self):
        self.assertTrue(r.lost("target", 6 * H, 0, 6 * H))
        self.assertFalse(r.lost("target", 6 * H, 0, 6 * H, False))
        for orig in (True, False):
            self.assertTrue(r.lost("loss50", H, 49, None, orig))
            self.assertFalse(r.lost("loss50", H, 50, None, orig))
            self.assertTrue(r.lost("silent12", 6 * H, 0, None, orig))
            self.assertFalse(r.lost("silent12", 18 * H, 0, None, orig))

    def test_saved_and_tampered(self):
        data = json.loads(r.OUT.read_bytes())
        r.verify(data)
        s = data["scenarios"]["loss50"]["arms"]
        self.assertEqual(s["none"]["both"], 347)
        self.assertGreater(s["repeat6"]["both"], s["none"]["both"])
        s["repeat6"]["gain"] += 1
        with self.assertRaises(ValueError):
            r.verify(data)
