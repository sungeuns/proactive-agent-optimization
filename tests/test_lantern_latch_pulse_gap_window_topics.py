"""Offline topic checks against individual price paths and read opportunities."""

import unittest
from collections import Counter
from copy import deepcopy
from functools import cache
from itertools import pairwise, product
from random import Random
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_topics as study
from tools import lantern_latch_pulse_gap_window_topics as core

END = 7 * 86400
READS = (*range(1800, END, 3600), END)
WIDTHS = (1, 5, 10, 20, 100)
BAND = (78, 82)


def latest(changes, cap):
    """Most recent descent that still qualifies at the end of the supplied path."""
    if not changes or changes[-1][2] > cap:
        return None
    return max(
        (t for t, before, after in changes if after <= cap < before), default=None
    )


def fixture(rng, n):
    # Include consecutive edits on either side of publication, poll and close.
    edges = [1, 2, 3, 1800, 1801, *range(2700, 2711), *range(END - 9, END + 1)]
    edits = []
    for i in range(n):
        times = rng.sample(edges, rng.randint(1, 10))
        times += [rng.randint(1, END) for _ in range(4)]
        before = rng.randint(74, 86)
        for t in sorted(set(times)):
            after = rng.randint(74, 86)
            if after != before:
                edits.append((t, i, before, after))
                before = after
    return sorted(edits)


class Topics(unittest.TestCase):
    def test_group_partition_even_when_last_catalog_is_small(self):
        for size in range(1, 101):
            for width in WIDTHS:
                actual = core.groups(size, width)
                count = max(1, size // width)
                # Group j starts at ceil(j * size / count).
                starts = [(j * size + count - 1) // count for j in range(count + 1)]
                expected = [
                    j for j, (a, b) in enumerate(pairwise(starts)) for _ in range(a, b)
                ]
                self.assertEqual(actual, expected)
                self.assertGreaterEqual(min(Counter(actual).values()), min(width, size))
        for args in ((True, 1), (5, True), (0, 1), (101, 100), (100, 4)):
            with self.assertRaises(ValueError):
                core.groups(*args)

    def test_exhaustive_reentries_unchanged_values_and_partial_band(self):
        for values in product((77, 78, 80, 82, 83), repeat=5):
            changes = [(t, b, a) for t, (b, a) in enumerate(pairwise(values), 1)]
            intervals = core.ranges(changes, BAND)
            flattened = [
                (cap, origin)
                for lo, hi, origin in intervals
                for cap in range(lo, hi + 1)
            ]
            expected = [
                (cap, t)
                for cap in range(78, 83)
                if (t := latest(changes, cap)) is not None
            ]
            self.assertEqual(flattened, expected)
            for cap in range(77, 84):
                self.assertEqual(core.match(intervals, cap), dict(expected).get(cap))
        self.assertFalse(core.crossing(78, 77, BAND))
        self.assertTrue(core.crossing(83, 82, BAND))
        self.assertFalse(core.crossing(84, 83, BAND))

    def test_exact_ms_cut_and_pending_revision(self):
        t = 1_000
        release = t + 5_000 + 45 * 60_000
        raw = [
            (t, 0, 85, 80),
            (release - 5_000, 1, 90, 78),
            (release - 4_999, 2, 90, 79),
            (release - 1, 0, 80, 86),
            (release + 1, 1, 78, 81),
        ]
        first, second = core.publications(raw, [BAND] * 3)
        self.assertEqual(first[0], release)
        self.assertEqual(
            [(i, p, until) for i, p, until, *_ in first[1]],
            [(0, 80, release + 4_999), (1, 78, release + 5_000)],
        )
        self.assertEqual(second[0], release + 1 + 45 * 60_000)
        self.assertEqual([i for i, *_ in second[1]], [2])
        for invalid in ((t, 0, 80, 85), (t + 1, 0, 79, 85)):
            with self.assertRaises(ValueError):
                list(core.publications([raw[0], invalid], [BAND]))

    def test_publication_matches_known_prefix_and_all_five_thresholds(self):
        rng = Random(200)
        for _ in range(50):
            raw = [(1000 * t, i, b, a) for t, i, b, a in fixture(rng, 3)]
            bounds = [BAND] * 3
            previous = 0
            for pub, rows in core.publications(raw, bounds):
                prefix = [e for e in raw if e[0] <= pub]
                self.assertIn((pub, rows), list(core.publications(prefix, bounds)))
                actual = {
                    i: (price, firm, segments) for i, price, firm, segments, _ in rows
                }
                self.assertEqual(len(rows), len(actual))
                for item in range(3):
                    edits = [(t + 5000, b, a) for t, i, b, a in prefix if i == item]
                    applied = [e for e in edits if previous < e[0] <= pub]
                    public = any(
                        a <= cap < b for _, b, a in applied for cap in range(78, 83)
                    )
                    self.assertEqual(item in actual, public)
                    if public:
                        price, firm, segments = actual[item]
                        self.assertEqual(price, applied[-1][2])
                        pending = [t for t, _, _ in edits if t > pub]
                        self.assertEqual(firm, min([pub + 5000, END * 1000, *pending]))
                        for cap in range(78, 83):
                            self.assertEqual(
                                core.match(segments, cap), latest(applied, cap)
                            )
                previous = pub


class Weekly(unittest.TestCase):
    def test_no_event_still_costs_a_close_and_cannot_pass_recall(self):
        row = study.empty()
        study.week(row, [], [100] * 17)
        r = study.totals({"panels": {"quiet": row}}, ("quiet",))
        self.assertEqual((r["target"], r["strict"], r["source"]), (0, 0, 1))
        for counts in r["widths"].values():
            self.assertEqual((counts["full"], counts["selective"]), (18, 169 + 17))
            self.assertFalse(counts["hourly_10x"])
            self.assertFalse(counts["hourly_100x"])

    def test_original_expiry_and_applied_expiry_are_distinct(self):
        # First publication at 2706s, attempted at 2707s. An edit submitted
        # then takes effect at 2712s but already closes the original episode.
        for end, eligible, strict in (
            (2705, 0, 0),
            (2706, 1, 0),
            (2707, 1, 0),
            (2708, 1, 1),
        ):
            row = study.empty()
            study.week(row, [(1, 0, 90, 80), (end, 0, 80, 90)], [100])
            self.assertEqual(
                (row["target"], row["eligible"], row["strict"]), (1, eligible, strict)
            )
        row = study.empty()
        study.week(row, [(END - 5, 0, 90, 80), (END - 4, 1, 90, 80)], [100, 100])
        self.assertEqual(
            (row["target"], row["publications"], row["eligible"]), (2, 1, 0)
        )
        self.assertEqual(row["widths"]["100"]["filtered"], 0)

    def test_week_against_individual_observations_and_explicit_subscribers(self):
        rng = Random(201)
        for n in (3, 11, 21):
            for _ in range(10):
                edits = fixture(rng, n)
                row = study.empty()
                study.week(row, edits, [100] * n)
                public = [
                    (t, i)
                    for t, i, b, a in edits
                    if any(a <= x < b for x in range(78, 83))
                ]
                targets = {}
                for t, i, b, a in edits:
                    if a <= 80 < b:
                        end = next(
                            (s for s, j, _, p in edits if j == i and s > t and p > 80),
                            END + 1,
                        )
                        if any(t <= read < end and read - t <= 10800 for read in READS):
                            targets[i, t] = end
                self.assertEqual(row["target"], len(targets))
                releases = []
                for t, _ in public:
                    if t + 5 <= END and (not releases or t + 5 > releases[-1]):
                        releases.append(min(t + 5 + 2700, END))
                self.assertEqual(row["publications"], len(releases))
                previous = 0
                eligible = set()
                groups = []
                for pub in releases:
                    groups.append({i for t, i in public if previous < t + 5 <= pub})
                    for i in groups[-1]:
                        known = [
                            (t, b, a) for t, j, b, a in edits if i == j and t <= pub
                        ]
                        start = latest(
                            [e for e in known if previous < e[0] + 5 <= pub], 80
                        )
                        pending = [t + 5 for t, _, _ in known if t + 5 > pub]
                        if start is not None and pub + 4.63 < min(
                            [END, pub + 5, *pending]
                        ):
                            eligible.add((i, start, pub + 1))
                    previous = pub
                strict = sum(
                    at < targets.get((i, t), 0) and at - t <= 10800
                    for i, t, at in eligible
                )
                self.assertEqual(
                    (row["eligible"], row["strict"]), (len(eligible), strict)
                )
                active = {i for i, _ in targets}
                for width in WIDTHS:
                    topics = core.groups(n, width)
                    dest = row["widths"][str(width)]
                    arrivals = []
                    filtered = 0
                    for i, topic in enumerate(topics):
                        arrivals.extend(
                            i
                            for items in groups
                            if any(topics[j] == topic for j in items)
                        )
                        # Final slot is already paid by the common close.
                        hourly = {
                            next(x for x in READS if x >= t)
                            for t, j in public
                            if topics[j] == topic
                        }
                        filtered += len(hourly - {END})
                    self.assertEqual(dest["deliveries"], len(arrivals))
                    self.assertEqual(
                        dest["active_deliveries"], sum(i in active for i in arrivals)
                    )
                    self.assertEqual(dest["filtered"], filtered)


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Verify the previous experiment once across all tamper checks.
        cls.enterClassContext(
            patch.object(study.prior, "read", cache(study.prior.read))
        )
        cls.doc = study.read()

    def test_full_cost_includes_origin_and_device_closes(self):
        r = study.totals(self.doc)
        self.assertEqual(
            (r["weeks"], r["item_weeks"], r["publications"]), (3500, 345000, 20240)
        )
        self.assertEqual(
            (r["strict"], r["target"], r["eligible"]), (24963, 25082, 24973)
        )
        self.assertEqual((r["hourly"], r["three"]), (348500 * 169, 348500 * 57))
        for width, cost in zip(
            WIDTHS, (401046, 522525, 663415, 923099, 2367138), strict=True
        ):
            d = r["widths"][str(width)]
            self.assertEqual(d["full"], cost)
            self.assertEqual(cost, d["deliveries"] + 345000 + 3500 + 20240)
            self.assertEqual(d["with_origin"], cost + 20240)
            self.assertEqual(d["selective"], 3500 * 169 + 345000 + d["filtered"])
            self.assertTrue(d["hourly_10x"])
            self.assertEqual(d["hourly_100x"], width in (1, 5))
        main = r["widths"]["10"]
        self.assertEqual(
            (main["undersized"], main["devices"], main["selective"]),
            (120, 639675, 1232850),
        )
        self.assertEqual(main["busy"], 124652)
        misses = {
            y
            for y in self.doc["panels"]
            if not study.totals(self.doc, (y,))["widths"]["5"]["hourly_100x"]
        }
        self.assertEqual(misses, {"2019", "2020", "2022", "2025"})

    def test_reject_inconsistent_evidence(self):
        for key in ("items", "comparisons", "strict"):
            doc = deepcopy(self.doc)
            doc["panels"]["2025"][key] = 999999
            with self.assertRaises(ValueError):
                study.check(doc)
        doc = deepcopy(self.doc)
        doc["panels"]["2025"]["widths"]["1"]["deliveries"] += 1
        with self.assertRaises(ValueError):
            study.check(doc)
