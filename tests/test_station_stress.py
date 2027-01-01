"""Synthetic tapes plus aggregate cross-checks. No archive required."""

import json
import unittest

from optional import station_stress as lab


def week(times, amounts):
    first = next(
        (t for t, p in zip(times, amounts, strict=True) if p is not None and p <= 80),
        None,
    )
    return lab.base.Week(times, amounts, 80, first)


class StationStressTests(unittest.TestCase):
    def test_training_uses_timely_slots_and_earliest_exact_fallback(self):
        early = week((0, 895), (100, 80))
        short = week((0, 1750, 1820), (100, 75, 100))
        late = week((0, 2701), (100, 75))
        # Next quarter after 2701 would display 914s after the opening.
        order, backup = lab.train([early, short, short, late])
        self.assertEqual(order[:2], [1800, 900])
        self.assertEqual(backup, 1800)
        result = lab.study([early, short, short, late], [late] * 10)
        self.assertEqual(result["timely_slots_ranked_s"], order)
        self.assertEqual(result["fallback_s"], backup)

    def test_stale_packet_cannot_substitute_for_a_current_read(self):
        w = week((0, 100, 200), (100, 80, 85))
        packets = lab.deliver(w, [lab.STALE, lab.STALE], lab.STALE)
        self.assertEqual(packets, [(700, 100, 100), (800, 80, 80)])
        self.assertEqual(lab.run(w, packets, "amount", 2)[0], (False, False, False, 1))
        out = lab.deliver(w, [lab.LATE, 0], lab.LATE)
        self.assertEqual(out, [(800, 80, 85), (1900, 100, 80)])
        self.assertEqual(lab.run(w, out, "amount", 2)[0], (False, False, False, 1))

    def test_timer_recovers_a_lost_hint_and_can_displace_a_later_opening(self):
        w = week((0, 100), (100, 80))
        lost = lab.deliver(w, [lab.LOSS], lab.LOSS)
        self.assertEqual(lab.run(w, lost, "amount", 2)[0].reads, 0)
        self.assertEqual(
            lab.run(w, lost, "reserve", 2, [900]), ((True, True, False, 1), 1)
        )
        w = week((0, 100, 150, 1200, 2000), (100, 80, 100, 78, 100))
        packets = lab.deliver(w, [0] * 4, 0)
        a = lab.run(w, packets, "amount", 2)
        b = lab.run(w, packets, "reserve", 2, [2700])
        self.assertEqual(a, ((True, False, False, 2), 0))
        self.assertEqual(b, ((False, False, False, 2), 1))
        self.assertEqual(lab.compare([b], [a])["lost"], 1)
        outcomes = {"amount": [a], "reserve": [b]}
        self.assertEqual(
            lab.displaced([w], [packets], outcomes, 2, 2700), {"before_timer": 1}
        )

    def test_timer_tie_outage_display_and_week_end(self):
        w = week((0, 300, 915), (100, 70, None))
        packets = lab.deliver(w, [0, 0], 0)
        result = lab.run(w, packets, "reserve", 7, [900])
        self.assertEqual(result, ((False, False, True, 1), 1))
        late = week((0, lab.base.WEEK - 615), (100, 70))
        packets = lab.deliver(late, [0], 0)
        self.assertEqual(lab.run(late, packets, "any", 2)[0].reads, 0)

    def test_archived_clean_replay_matches_primary_study(self):
        data = json.loads(lab.REPORT.read_bytes())
        primary = json.loads(lab.base.REPORT.read_bytes())
        self.assertEqual(data["archive_sha256"], primary["archive_sha256"])
        held = primary["heldout"]
        self.assertEqual(data["watches"], held["watches"])
        self.assertEqual(data["eligible"], held["eligible"])
        self.assertEqual(data["generated"], held["material_changes"])
        for cap in ("2", "7"):
            for rule in ("amount", "cut", "any"):
                reference = held["by_budget_vs_trained"][cap][rule]
                current = data["signals"]["clean"][cap][rule]
                for key in ("timely", "correct", "reads", "incorrect"):
                    self.assertEqual(current[key], reference[key])
            clock = data["controls"][cap]
            for signal in data["signals"].values():
                self.assertLessEqual(signal["delivered"], data["generated"])
                arm = signal[cap]
                self.assertEqual(
                    sum(arm["displaced_reads"].values()),
                    arm["reserve_vs_amount"]["lost"],
                )
                self.assertLessEqual(arm["reserve"]["timer_reads"], data["watches"])
                for rule in lab.RULES:
                    self.assertLessEqual(arm[rule]["reads"], int(cap) * data["watches"])
                for a, b, pair in (
                    (arm["amount"], clock, arm["amount_vs_clock"]),
                    (arm["reserve"], arm["amount"], arm["reserve_vs_amount"]),
                ):
                    self.assertEqual(
                        a["correct"] - b["correct"], pair["gained"] - pair["lost"]
                    )
                    self.assertEqual(
                        a["timely"] - b["timely"],
                        pair["timely_gained"] - pair["timely_lost"],
                    )


if __name__ == "__main__":
    unittest.main()
