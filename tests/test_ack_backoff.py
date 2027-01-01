"""Bounded retries with no look-ahead at outages or private results."""

import json
import unittest

from optional import ack_backoff as p
from optional import bell_history as b

H = p.H


def plan(*rows):
    w = b.Window(
        (0, *(t for t, _ in rows)),
        (120, *(v for _, v in rows)),
        tuple(b.Signal(t, v, True, 99) for t, v in rows),
    )
    return p.plans(w, "fixture")


class BackoffTests(unittest.TestCase):
    def test_exact_offsets_and_boundaries(self):
        start = 123
        schedules = plan((start, 110))

        def offsets(name):
            return [s.time - start for s in schedules[name][0][-1][1:]]

        self.assertEqual(offsets("backoff"), [i * 1800 for i in (1, 3, 7, 15, 31, 47)])
        self.assertEqual(offsets("spread"), [1800 + i * 16560 for i in range(6)])
        self.assertEqual(offsets("flat"), [i * 1800 for i in range(1, 7)])
        self.assertEqual(offsets("grid30")[0], 1800 - start)
        self.assertEqual(offsets("clock1")[0], 3600 - start)
        self.assertEqual(offsets("clock6")[0], 21600 - start)
        self.assertEqual(schedules["backoff"][0][-1][1], schedules["flat"][0][-1][1])

    def test_replacement_wins_even_at_exact_retry_time(self):
        schedules = plan((1, 110), (1801, 0), (b.END - 1800, 90))
        for name in ("flat", "spread", "backoff"):
            self.assertEqual([len(t) for _, _, t in schedules[name]], [1, 1, 1])
        tape, counts = p.wire(schedules, "backoff", "clean")
        self.assertEqual(counts[2], 0)
        self.assertEqual([x[3] for x in tape], [110, 0, 90])

    def test_replies_stop_all_six_retries_even_if_consumer_never_reads(self):
        schedules = plan((H, 110))
        raw, counts = p.wire(schedules, "backoff", "clean")
        self.assertEqual((len(raw), counts[2], counts[4]), (7, 6, 0))
        ack, cost = p.wire(schedules, "backoff_ack", "clean")
        self.assertEqual((len(ack), cost[2], cost[4]), (1, 0, 1))

    def test_complete_outage_and_aligned_phases(self):
        schedules = plan((6 * H, 110))
        flat, _ = p.wire(schedules, "flat_ack", "silent12")
        self.assertEqual(flat, [])
        tape, c = p.wire(schedules, "backoff_ack", "silent12")
        self.assertEqual(tape, [(21 * H + 1800 + 600, 1, 6 * H, 110)])
        self.assertEqual(c[2], 5)
        for label in p.NAMES:
            self.assertEqual(
                p.wire(schedules, label, "silent12"), p.wire(schedules, label, "from6")
            )
        at_end = plan((6 * H, 110))
        self.assertEqual(p.wire(at_end, "backoff_ack", "from18")[1][2], 0)

    def test_competing_schedule_wins_when_signal_is_updated_earlier(self):
        # The evenly spread schedule can retry between 18:00 and 18:30,
        # before the update that cancels the next exponential retry.
        schedules = plan((13 * H, 110), (19 * H, 130))
        spread, _ = p.wire(schedules, "spread_ack", "silent12")
        exp, _ = p.wire(schedules, "backoff_ack", "silent12")
        self.assertEqual([row[3] for row in spread], [110, 130])
        self.assertEqual([row[3] for row in exp], [130])

    def test_reverse_loss_is_independent_and_only_changes_duplicates(self):
        schedules = plan((H, 110))
        sends = schedules["backoff"][0][2]
        sends[:] = [x._replace(draw=99, ack_draw=0) for x in sends]
        one, c = p.wire(schedules, "backoff_ack", "loss50")
        two, d = p.wire(schedules, "backoff_ack", "duplex")
        self.assertEqual(one, two[:1])
        self.assertEqual((c[2], d[2], d[4], d[5]), (0, 6, 7, 0))

    def test_shifted_outage_separates_hourly_and_six_hour_grid(self):
        w = plan((7 * H, 110))
        for label, first in (("clock1", 19 * H), ("clock6", 24 * H)):
            tape, _ = p.wire(w, label, "from0630")
            self.assertEqual(tape[0][0], first + 600)
        self.assertEqual(p.wire(plan((H * 6 + 1800, 110)), "none", "from1830")[1][1], 1)
        self.assertEqual(
            p.wire(plan((H * 18 + 1800, 110)), "none", "from1830")[1][1], 0
        )

    def test_frozen_prior_and_mutation(self):
        d = json.loads(p.OUT.read_bytes())
        p.verify(d)
        s = d["scenarios"]["loss50"]
        self.assertEqual((s["clock1"]["both"], s["grid30"]["both"]), (961, 960))
        s["backoff_ack"]["messages"] -= 1
        with self.assertRaises(ValueError):
            p.verify(d)
        s["backoff_ack"]["messages"] += 1
        s["clock1"]["backoff_gain"] += 1
        with self.assertRaises(ValueError):
            p.verify(d)
