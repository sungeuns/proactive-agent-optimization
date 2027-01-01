"""No raw data needed. Tiny irregular traces and immutable aggregate checks."""

import json
import unittest
from unittest.mock import patch

from optional import stream_interest as s


def fixture(prices, mode=False, phase=0):
    slots = [{1: x} if x is not None else {} for x in prices]
    records, public = s.publish({1: 100}, slots, mode)
    result, hist = s.tally({1: [(2, 95, phase)]}, slots, records)
    return records[1], public, result, hist


class StreamTests(unittest.TestCase):
    def test_enrollment_uses_only_training_no_purchases_or_already_inside(self):
        panel = s.p.new_panel()
        for i in range(1, 6):
            for day in (3, 4):
                s.p.collect(panel, day, "view", i, 1, "1.00")
        s.p.collect(panel, 5, "purchase", 1, 1, "1.00")
        s.p.collect(panel, 6, "cart", 5, 1, "1.00")
        panel[1][13] = {1: 100, 3: 0, 4: 95, 5: 96}
        with patch.object(s.p, "assignment", return_value=(4, 3)):
            groups, st = s.enroll("m", panel)
        self.assertEqual(st["return-10"]["eligible"], 4)
        self.assertEqual(st["return-10"]["watches"], 1)
        self.assertEqual(groups["cart-10"][5], [(1, 95, 3)])
        self.assertEqual(st["return-1"]["eligible"], 0)

    def test_conflicts_stay_unknown_and_gaps_do_not_create_changes(self):
        bucket = {}
        for x in (95, 94, 95):
            s.merge(bucket, 1, x)
        self.assertEqual(bucket, {1: 0})
        records, public, _, _ = fixture([100, 95, 0, None, 95, 100])
        self.assertEqual(records, [(1, 95), (5, 100)])
        self.assertEqual(public["disagree"], 1)

    def test_one_hour_strict_expiry_and_later_observation(self):
        for phase in (0, 3, 4, 7):
            row = fixture([95] * 8, phase=phase)[2]
            self.assertEqual(row["confirmed"], int(phase < 4))
        row = fixture([95, None, None, None, None, 95, 95, 95], "once", 7)[2]
        self.assertEqual(row["confirmed"], 1)
        self.assertEqual(row["late"], 1)

    def test_current_price_missing_newer_event_supersedes(self):
        row = fixture([95, None, None, 0], phase=3)[2]
        self.assertEqual((row["valid"], row["attempts"], row["confirmed"]), (1, 1, 0))
        row = fixture([95, 100, 100, 100], phase=3)[2]
        self.assertEqual((row["instant"], row["valid"]), (1, 0))

    def test_same_price_refresh_and_low_only_control(self):
        series = [100] * 8 + [95] * 13 + [101] * 7
        changes = fixture(series)[0]
        self.assertEqual(changes, [(8, 95), (21, 101)])
        self.assertEqual(fixture(series, "once")[0], [(8, 95), (12, 95), (21, 101)])
        self.assertEqual(
            fixture(series, "lower")[0],
            [(8, 95), (12, 95), (16, 95), (20, 95), (21, 101)],
        )
        self.assertGreater(len(fixture(series, True)[0]), 5)

    def test_batched_personal_and_shared_events(self):
        slots = [{i: 100 for i in range(101)}]
        records, public = s.publish({i: 110 for i in range(101)}, slots, False)
        group = {i: [(j, 100, j % 8) for j in range(101)] for i in range(101)}
        counts, hist = s.tally(group, slots, records)
        self.assertEqual(hist, {101: 101})
        self.assertEqual((counts["individual"], counts["personal"]), (10201, 202))
        self.assertEqual(
            (counts["unique"], counts["shared"], counts["split"]), (101, 2, 16)
        )
        self.assertEqual(public["known_pack"], 2)
        self.assertEqual(counts["instant"], 10201)

    def test_cap_stops_after_three_missing_checks(self):
        rows = [None] * 32
        for i in (0, 8, 16, 24, 25):
            rows[i] = 95
        result = fixture(rows, "lower", 1)[2]
        self.assertEqual(
            (result["attempts"], result["unobserved"], result["confirmed"]), (3, 3, 0)
        )

    def test_saved_results_and_mutations(self):
        data = json.loads(s.OUT.read_bytes())
        s.verify(data)
        record = data["cosmetics_november"]["cases"]["return-10"]
        self.assertEqual(
            (record["personal"], record["shared"], record["at100"]), (5847, 487, 0)
        )
        record["cost"]["direct"] += 1
        with self.assertRaises(ValueError):
            s.verify(data)
        record["cost"]["direct"] -= 1
        record["ranges"]["1"][0] += 1
        with self.assertRaises(ValueError):
            s.verify(data)
