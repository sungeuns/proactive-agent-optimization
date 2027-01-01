"""Wire-level independent checks using isolated scripted signals."""

import itertools
import json
import unittest

from optional import ack_history as a
from optional import bell_history as b
from optional import bell_recover as r

H = a.H


def timeline(*rows):
    return b.Window(
        (0, *(t for t, p in rows)),
        (140, *(p for t, p in rows)),
        tuple(b.Signal(t, p, True, 99) for t, p in rows),
    )


def wire(w, policy="ack", fault="clean", hours=6, draws=None):
    events = a.revisions(w, "fixture")
    for _, _, times in events:
        for i, s in enumerate(times):
            if draws and s.time in draws:
                fwd, rev = draws[s.time]
                times[i] = a.Send(s.time, fwd, rev)
    tape, row = a.channel(events, fault, hours * H, policy)
    return tape, dict(zip(a.FIELDS[:11], row, strict=True))


class AcknowledgmentTests(unittest.TestCase):
    def test_only_latest_retry_matches_predecessor(self):
        w = timeline((1, 130), (H, 110), (6 * H, 0), (8 * H, 120), (10 * H, 90))
        prior = [(t, s.time, d) for t, s, d in r.schedule(w, "fixture")]
        slots = [
            (slot.time, s.time, slot.draw)
            for s, _, times in a.revisions(w, "fixture")
            for slot in times[1:]
            if slot.time % (6 * H) == 0
        ]
        self.assertEqual(slots, prior)
        self.assertEqual(slots[0][:2], (12 * H, 10 * H))

    def test_stop_on_exact_return_boundary(self):
        for offset, n in ((0, 0), (1, 1)):
            w = timeline((6 * H - 2 * r.LAG + offset, 90))
            tape, row = wire(w)
            self.assertEqual(row["extra"], n)
            self.assertEqual(row["copies"], n)
            self.assertEqual(row["stored"], 1)
            self.assertEqual(row["reply"], n + 1)
            self.assertEqual(row["reply_current"], 1)
            self.assertEqual(len(tape), n + 1)

    def test_late_ack_does_not_cancel_next_version(self):
        w = timeline((H, 90), (H + 30, 135))
        tape, row = wire(w, fault="loss50", draws={H + 30: (0, 99), 6 * H: (99, 99)})
        self.assertEqual(
            [(t, k, s) for t, k, s, _ in tape],
            [(H + 600, 0, H), (6 * H + 600, 1, H + 30)],
        )
        self.assertEqual(row["reply_in"], 2)
        self.assertEqual(row["reply_current"], 1)
        self.assertEqual(row["extra"], 1)

    def test_duplicate_replies_after_ack_loss(self):
        w = timeline((H, 110))
        _, row = wire(w, "half", draws={H: (99, 0), 6 * H: (99, 99)})
        self.assertEqual((row["extra"], row["reply"], row["reply_in"]), (1, 2, 1))
        blind, plain = wire(w, "blind")
        ack, black = wire(w, "blackhole")
        self.assertEqual(ack, blind)
        self.assertEqual(black["reply_in"], 0)
        self.assertEqual(black["messages"], plain["messages"] * 2)
        _, slow = wire(w, "slow")
        self.assertEqual(slow["extra"], 2)

    def test_no_reply_after_expiry_or_near_final_slot(self):
        w = timeline((1, 110))
        tape, row = wire(w, "blackhole")
        self.assertEqual(row["expired"], 1)
        self.assertEqual(row["reply"], len(tape) - 1)
        near = timeline((b.END - H, 110))
        self.assertEqual(wire(near)[1]["reply"], 1)
        self.assertEqual(wire(near, "last")[1]["reply"], 0)

    def test_mailbox_does_not_depend_on_private_state(self):
        w = timeline((H, 100), (2 * H, 150), (3 * H, 100), (4 * H, 120), (5 * H, 100))
        tape, row = wire(w)
        self.assertEqual(row["reply"], 5)
        for cap, checks, hits in ((120, 4, 2), (90, 1, 0)):
            outcome = r.simulate(w, cap, b.episodes(w, cap), tape)
            self.assertEqual((outcome[3], outcome[4], outcome[2]), (checks, 0, hits))
            self.assertEqual(wire(w)[1], row)

    def test_outage_and_retries_share_fault(self):
        w = timeline((7 * H, 110))
        tape, row = wire(w, fault="silent12")
        self.assertEqual((row["original_in"], row["extra"], row["extra_in"]), (0, 2, 1))
        self.assertEqual(tape, [(18 * H + r.LAG, 1, 7 * H, 110)])

    def test_posthoc_half_hour_and_six_retry_cap(self):
        w = timeline((H, 110), (8 * H, 125))
        fine = a.revisions(w, "fixture", H // 2)
        tape, counts = a.channel(fine, "clean", H // 2, "cap")
        self.assertEqual(counts[2], 12)
        self.assertEqual(
            [t - 600 for t, k, _, _ in tape if k],
            [base + i * H // 2 for base in (H, 8 * H) for i in range(1, 7)],
        )
        self.assertEqual(a.channel(fine, "clean", H // 2, "ack")[1][2], 0)

    def test_all_loss_patterns_for_small_posting_series(self):
        w = timeline((1, 110))
        s = w.pulses[0]
        for draws in itertools.product((0, 99), repeat=8):
            sends = [
                a.Send(t, draws[i], draws[i + 4])
                for i, t in enumerate([1, 6 * H, 12 * H, 18 * H])
            ]
            # One-way latency 600 s, so a round trip completes before the next slot.
            stop = next((i for i, x in enumerate(sends) if x.draw and x.ack_draw), 3)
            expected = [x.time + 600 for x in sends[: stop + 1] if x.draw]
            tape, counts = a.channel([(s, 24 * H, sends)], "loss50", 6 * H, "half")
            self.assertEqual([row[0] for row in tape], expected)
            self.assertEqual(counts[2], stop)
            self.assertEqual(counts[4], len(expected))
            self.assertEqual(counts[10], stop + 1 + len(expected))

    def test_frozen_and_tampered_results(self):
        d = json.loads(a.OUT.read_bytes())
        a.verify(d)
        s = d["scenarios"]["loss50"]
        self.assertEqual((s["none"]["both"], s["blind6"]["both"]), (347, 865))
        s["ack6"]["messages"] -= 1
        with self.assertRaises(ValueError):
            a.verify(d)
        s["ack6"]["messages"] += 1
        s["ack6"]["stored"] -= 1
        with self.assertRaises(ValueError):
            a.verify(d)
