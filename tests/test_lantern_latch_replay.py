"""Compare the compressed price information to independent finite histories."""

import unittest
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_replay as replay
from optional.lantern_route_shop import frame
from optional.lantern_route_trial import state


class LatchReplay(unittest.TestCase):
    def test_every_path_through_equality_and_one_won_changes(self):
        for length in range(1, 7):
            for tail in product((99, 100, 101), repeat=length - 1):
                prices = [100, *tail]
                tables = {key: replay.summarize(prices, key) for key in replay.TABLES}
                offers = replay.proposals(100, 100, length - 1, tables)
                live = 101 not in tail
                self.assertEqual(offers["history"], prices[-1] if live else None)
                self.assertEqual(offers["peak"], offers["history"])
                stale = replay.outcome(prices, 100, offers["frozen"])
                self.assertEqual(stale["stale"], prices[-1] != 100)
                self.assertEqual(stale["false"], not live)
                self.assertEqual(stale["stale_live"], live and prices[-1] != 100)
                latest = replay.outcome(prices, 100, offers["latest"])
                self.assertEqual(latest["revived"], not live and prices[-1] <= 100)
                same = replay.outcome(prices, 100, offers["same"])
                self.assertEqual(same["revived_same"], not live and prices[-1] == 100)

    def test_transient_postcode_does_not_disappear_from_peak(self):
        # An interval splits for exactly one revision. Endpoints coincide again.
        all_low = state(frame(base=5000, b=0))
        high = state(frame(single=5001, code="04524", base=5000, p=35, r=30))
        drops = [["04523", "04525", 101000, 100000]]
        segments = list(replay.blocks([all_low, high, all_low], drops))
        self.assertEqual(len(replay.table_rows(segments, "current")), 1)
        peak = replay.table_rows(segments, "peak")
        self.assertEqual(len(peak), 3)
        for fmt in replay.FORMATS:
            rows, size = replay.read_table(peak, fmt)
            self.assertGreater(size, 0)
            for code in ("04523", "04524", "04525"):
                expected = [100000, 100001 if code == "04524" else 100000]
                self.assertEqual(replay.lookup(rows, code), expected)
            for wrong in (rows[1:], rows + rows):
                with self.assertRaises(ValueError):
                    replay.lookup(wrong, "04523")
        with self.assertRaises(ValueError):
            list(replay.blocks([all_low, dict(high, sku="LOC02")], drops))

    def test_public_segments_do_not_fill_gaps(self):
        segments = [
            ("00000", "00000", [1]),
            ("00001", "00001", [1]),
            ("99999", "99999", [1]),
        ]
        self.assertEqual(
            replay.table_rows(segments, "peak"),
            [["00000", "00001", 1, 1], ["99999", "99999", 1, 1]],
        )
        with self.assertRaises(ValueError):
            replay.proposals(
                100, 100, 2, {"current": [100], "peak": [100, 100], "history": [100]}
            )

    def test_wrong_published_value_detected_even_when_budget_unaffected(self):
        data = replay.trial.load("repeat")["record"]["rows"][:2]
        states = [r["full"][1][0]["state"] for r in data]
        carts = [
            {
                code: int(s[1]["cart"]["totals"]["total_price"])
                for code, s in zip(replay.SAMPLES, r["truth"], strict=True)
            }
            for r in data
        ]
        normal = replay.read_table

        def broken(rows, fmt):
            got, n = normal(rows, fmt)
            if fmt == "html":
                got[0][-1] -= 1
            return got, n

        with patch.object(replay, "read_table", broken), self.assertRaises(ValueError):
            replay.window(states, carts, 0)

    def test_pinned_cohorts_and_revivals(self):
        doc = replay.replay()
        self.assertEqual(replay.OUT.read_bytes(), replay.canonical(doc))
        self.assertFalse(doc["clock_enforced"])
        self.assertEqual(doc["next_publication_before_expiry_in_source"], [16, 17])
        for delay, n, live, returned, same in (
            (0, 250, 250, 0, 0),
            (1, 250, 117, 0, 0),
            (2, 245, 34, 60, 16),
            (4, 217, 17, 53, 16),
            (8, 152, 5, 53, 5),
        ):
            data = doc["delay"][str(delay)]
            score = data["results"]
            self.assertEqual(data["cohort"]["starts"], n)
            self.assertEqual(score["peak"], score["history"])
            self.assertEqual(score["peak"]["correct"], live)
            self.assertEqual(score["peak"]["sent"], live)
            self.assertEqual(score["latest"]["revived"], returned)
            self.assertEqual(score["same"]["revived_same"], same)
