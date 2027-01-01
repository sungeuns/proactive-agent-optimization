"""Independent calendar outage, subset, and budget checks for Rebound."""

import hashlib
import json
import unittest
from itertools import groupby, product

from optional import rebound_bounds as bounds


def schedules(path, caps, runs, width):
    # Generate the outage by exhaustive binary connectivity timelines. A long
    # consecutive run can use two adjacent outage blocks. No interval unions.
    timelines = []
    for connected in product((False, True), repeat=len(path)):
        needed = sum(
            (len(tuple(g)) + width - 1) // width
            for up, g in groupby(connected)
            if not up
        )
        if needed <= runs:
            timelines.append(connected)
    mandatory = set()
    for up in timelines:
        for cap in caps:
            for t, x in enumerate(path):
                if up[t] and x is not None and x <= cap:
                    mandatory.add(t)
                    break
    return sum(2**t for t in mandatory)


class ReboundBounds(unittest.TestCase):
    def test_calendar_against_direct_first_reachable(self):
        for length in range(5):
            calendars = list(product((0, 1, 3, None), repeat=length))
            for m, w in ((0, 1), (1, 1), (1, 2), (2, 1), (1, 3), (2, 2)):
                for caps in ((0, 2, 3), (1, 2)):
                    for path in calendars:
                        self.assertEqual(
                            bounds.schedule(path, caps, m, w),
                            schedules(path, caps, m, w),
                            (path, caps, m, w),
                        )

    def test_duplicate_offers_and_cap_projection(self):
        self.assertEqual(bounds.schedule([7] * 10, [7], 1, 1), 3)
        self.assertEqual(bounds.schedule([7] * 10, [7], 2, 1), 7)
        self.assertEqual(bounds.schedule([7, 6, 5, 4, 3], [3, 4, 5, 6, 7], 0, 1), 31)
        # Prices 104 and 101 become equivalent if 103 is not supported.
        path = [104, 101, 99]
        self.assertEqual(bounds.schedule(path, [100, 110], 0, 1), 5)
        self.assertEqual(bounds.schedule(path, [100, 103, 110], 0, 1), 7)
        self.assertEqual(bounds.schedule(path, [102], 0, 1), 2)
        self.assertEqual(bounds.schedule([None, 0, 0], [0], 0, 1), 2)
        self.assertEqual(bounds.schedule([None, 0, 0], [0], 1, 1), 6)

    def test_real_gaps_and_two_disjoint_outages(self):
        # The second cheap quote is four ticks later. One four-tick block
        # cannot cover both. Two separated two-tick blocks can.
        path = [1, None, None, None, 1, 1]
        self.assertEqual(bounds.schedule(path, [1], 1, 4), 17)
        self.assertEqual(bounds.schedule(path, [1], 2, 2), 49)
        self.assertEqual(bounds.schedule(path, [1], 4, 1), 49)
        spaced = [1, None, 1, None, 1, 1]
        self.assertEqual(bounds.schedule(spaced, [1], 2, 2), 21)
        self.assertEqual(bounds.schedule(spaced, [1], 4, 1), 53)
        for sample in (path, spaced):
            for m, w in ((1, 4), (2, 2), (4, 1)):
                self.assertEqual(
                    bounds.schedule(sample, [1], m, w), schedules(sample, [1], m, w)
                )

    def test_publisher_uses_no_future_values(self):
        for seq in product((1, 2, 5, None), repeat=5):
            for m, w in ((1, 1), (1, 2), (2, 2)):
                rule = bounds.schedule(seq, (2, 4), m, w)
                for i in range(len(seq)):
                    self.assertEqual(
                        bounds.schedule(seq[:i], (2, 4), m, w), rule % (1 << i)
                    )

    def test_bad_limits_and_outages(self):
        for args in (
            ([], [], 1, 1),
            ([True], [1], 1, 1),
            ([0], [1, 1], 0, 2),
            ([1], [2, 1], 1, 1),
            ([2], [False], 1, 1),
            ([3], [2], 0, 0),
            ([-1], [1], 1, 1),
            ([1], [1], -1, 1),
            ([2], [1], 1, False),
        ):
            with self.assertRaises(ValueError):
                bounds.schedule(*args)

    def test_complete_enumeration_and_fixed_source(self):
        raw = bounds.OUT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "eeeeaea65f695aba7b327c1f6ca07118ea16639690a6a2158bdcaf001db98250",
        )
        recorded = json.loads(raw)
        self.assertEqual(bounds.report(), recorded)
        domains = recorded["domains"]
        self.assertEqual(set(domains), {"all", "gap", "single"})
        for k, stats in domains.items():
            p = 2 if k == "single" else 3
            self.assertEqual(stats["paths"], sum(4**i for i in range(6)))
            self.assertEqual(
                stats["join_every_tick"], sum(i * p * 4 ** (i - 1) for i in range(1, 6))
            )
            for variant in stats["variants"].values():
                # For each of four price states there is an unsent choice.
                # p states also admit an extra, emitted choice.
                self.assertEqual(
                    variant["subsets"], sum((p + 4) ** i for i in range(6))
                )
        v = domains["all"]["variants"]
        self.assertEqual(
            [v[k]["send"] for k in ("0x1", "1x1", "2x1", "1x2")],
            [2105, 3519, 4317, 4115],
        )
        self.assertEqual(v["1x2"]["strictly_smaller"], 195)
        self.assertEqual(v["1x2"]["saved_vs_arbitrary"], 202)
        self.assertEqual(v["1x1"]["offline_any"], 2673)
