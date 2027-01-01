"""Seven extra reads use arrival time, retain daily reads and pair real episodes."""

import unittest
from copy import deepcopy
from random import Random
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_allowance as study

DAY, WEEK = study.DAY, study.WEEK


def reference(signals, week, delay, lost):
    """Independent day buckets; filter on the arrival day before any choices."""
    buckets = [set() for _ in range(7)]
    for start, relevant in signals:
        at = start + delay
        day = at // DAY
        if relevant and day < 7 and not (lost and (week * 7 + day) % 5 == 2):
            buckets[day].add(at)
    first = [min(bucket, default=(d + 1) * DAY - 1) for d, bucket in enumerate(buckets)]
    later = [at for bucket in buckets for at in sorted(bucket)[1:]]
    return tuple(sorted(first + later[:7] + [WEEK]))


class AllowanceSchedule(unittest.TestCase):
    def test_delayed_arrival_midnight_day_end_outage_and_exact_week_close(self):
        rng = Random(418)
        for week in range(4, 24):
            for delay, lost in study.MODES.values():
                edges = [
                    day * DAY + delta - delay
                    for day in range(1, 8)
                    for delta in (-1, 0, 1)
                ]
                starts = edges + [rng.randint(1, WEEK) for _ in range(10)]
                signals = sorted(
                    [(t, True) for t in starts if 1 <= t <= WEEK] * 2
                    + [(rng.randint(1, WEEK), False) for _ in range(5)]
                )
                a = study.blank()["daily"]["now"]
                first = study.trigger.schedule(a, signals, week, delay, lost)
                queries = study.extend(first, signals, delay)
                self.assertEqual(queries, reference(signals, week, delay, lost))
                self.assertEqual(len(queries), len(set(queries)))
                self.assertTrue(set(first) <= set(queries))
                self.assertTrue(8 <= len(queries) <= 15)
                self.assertEqual(queries[-1], WEEK)

    def test_budget_exhaustion_still_reads_next_day_and_receives_every_signal(self):
        times = list(range(1, 11)) + [DAY, DAY + 1, WEEK]
        p = study.blank()
        study.score_week(p, 4, [(t, t + 1) for t in times], [(t, True) for t in times])
        for row, expected in (
            (p["daily"]["now"], (8, 2, 0, 3)),
            (p["arms"]["now"], (15, 9, 7, 10)),
        ):
            self.assertEqual(
                tuple(row[k] for k in ("requests", "triggered", "extra", "within3h")),
                expected,
            )
            self.assertEqual(row["sent"], 13)
            self.assertEqual(row["received"], 13)
            self.assertEqual(row["late_signals"], 1)
            self.assertEqual(row["fallback"], 5)

    def test_one_query_for_simultaneous_items_distinct_intersections(self):
        p = study.blank()
        # Two products share both endpoints. A third ends exactly on the hourly
        # check and a fourth starts then. Price changes precede checks.
        episodes = [(100, 2000), (100, 2000), (200, 1800), (1800, 2000)]
        signals = [(50, False)] + [(t, True) for t, _ in episodes]
        study.score_week(p, 4, episodes, signals)
        hourly = p["arms"]["hourly"]
        now = p["arms"]["now"]
        self.assertEqual(hourly["within3h"], 3)
        self.assertEqual((now["within3h"], now["intersection"]), (4, 3))
        self.assertEqual((now["triggered"], now["extra"], now["irrelevant"]), (3, 2, 1))
        self.assertEqual(p["daily"]["now"]["intersection"], 2)

    def test_overlap_is_not_minimum_of_counts_or_matching_timestamps(self):
        # Eight short intervals all end before the hourly check. The last
        # interval starts after the allowance runs out and is seen only hourly.
        p = study.blank()
        episodes = [(t, t + 1) for t in range(1, 9)] + [(9, 1801)]
        study.score_week(p, 4, episodes, [(t, True) for t, _ in episodes])
        self.assertEqual(p["arms"]["hourly"]["within3h"], 1)
        self.assertEqual(p["arms"]["now"]["within3h"], 8)
        self.assertEqual(p["arms"]["now"]["intersection"], 0)

    def test_already_expired_arrivals_consume_allowance_and_three_hours_inclusive(self):
        p = study.blank()
        episodes = [(1, 601), (2, 602), (3, 604)]
        study.score_week(p, 4, episodes, [(t, True) for t, _ in episodes])
        m10 = p["arms"]["m10"]
        self.assertEqual((m10["triggered"], m10["extra"]), (3, 2))
        # At 601 the first has expired, the other two are still open.
        self.assertEqual((m10["found"], m10["within3h"]), (2, 2))
        self.assertTrue(study.timely((100, 10901), (10900,)))
        self.assertFalse(study.timely((100, 10900), (10900,)))
        self.assertFalse(study.timely((100, 10902), (10901,)))

    def test_partial_final_catalog_and_first_twenty_quiet_stations(self):
        def histories(year, digest, support):
            self.assertEqual((year, digest), ("2020", study.YEARS["2020"]))
            support["selected"] = 21
            initial = study.base.ENROLL
            for _ in range(20):
                yield [initial], [1300000]
            t = study.base.START + 4 * WEEK
            yield (
                [initial, t, t + 1, t + 2, t + 3],
                [1300000, 1299000, 1280000, 1300000, 1280000],
            )

        with patch.object(study.field, "histories", histories):
            full = study.panel("2020")
        self.assertEqual(full["counts"]["episodes"], 2)
        self.assertEqual(full["counts"]["catalogs"], 2)
        self.assertEqual(full["arms"]["now"]["extra"], 1)
        part = full["first20"]
        self.assertEqual(part["counts"]["episodes"], 0)
        self.assertEqual(part["arms"]["now"]["requests"], 160)
        self.assertEqual(part["arms"]["now"]["sent"], 0)


class AllowanceStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.read()

    def test_prior_daily_and_hourly_results_exactly_equal_across_eight_years(self):
        old = study.trigger.read()
        for year in study.YEARS:
            t = study.totals(self.doc, (year,))
            previous = study.trigger.totals(old, (year,))
            for k in study.trigger.COUNTS:
                self.assertEqual(t[k], previous[k])
            for name in ("hourly", *study.MODES):
                first = t["arms" if name == "hourly" else "daily"][name]
                for k, expected in previous["arms"][name].items():
                    self.assertEqual(first[k], expected, (year, name, k))
                a = t["arms"][name]
                self.assertEqual(a["requests"], first["requests"] + a["extra"])
                self.assertEqual(a["requests_plus_sent"], a["requests"] + a["sent"])
                self.assertEqual(a["sent_bytes"], first["sent"] * 16)
                self.assertEqual(a["within3h"] + a["missed"] + a["late"], t["episodes"])

    def test_delay_cost_and_same_entry_retention_on_the_two_cohorts(self):
        for years, hourly, sent, outcomes in (
            (
                study.MAIN,
                22398,
                306497,
                [
                    (127163, 21366, 21279, 1036, 84),
                    (127165, 21395, 21376, 973, 118),
                    (127162, 21554, 21553, 783, 149),
                    (127122, 2537, 2537, 19522, 427),
                    (126042, 17590, 17517, 4326, 570),
                    (126025, 17550, 17537, 4324, 612),
                    (126023, 17674, 17673, 4182, 630),
                    (125993, 2222, 2222, 19394, 870),
                ],
            ),
            (
                study.EXTRA,
                2684,
                33433,
                [
                    (19818, 2693, 2672, 11, 1),
                    (19824, 2675, 2671, 12, 18),
                    (19824, 2668, 2668, 10, 27),
                    (19820, 183, 183, 2465, 57),
                    (19750, 2280, 2264, 369, 56),
                    (19758, 2267, 2264, 369, 69),
                    (19758, 2264, 2264, 367, 74),
                    (19754, 178, 178, 2430, 97),
                ],
            ),
        ):
            t = study.totals(self.doc, years)
            control = t["arms"]["hourly"]
            self.assertEqual(control["within3h"], hourly)
            for name, expected in zip(study.MODES, outcomes, strict=True):
                a = t["arms"][name]
                self.assertEqual(
                    tuple(
                        a[k]
                        for k in (
                            "requests",
                            "within3h",
                            "intersection",
                            "late",
                            "missed",
                        )
                    ),
                    expected,
                )
                self.assertEqual(a["sent"], sent)
                self.assertLessEqual(a["requests"] * 10, control["requests"])
                self.assertGreater(a["requests_plus_sent"] * 10, control["requests"])
                self.assertEqual(
                    a["intersection"] * 100 >= 95 * hourly, name in ("now", "m10", "h1")
                )

    def test_annual_exceptions_are_not_hidden_by_pooled_results(self):
        below_target = {}
        for year in study.YEARS:
            arms = study.totals(self.doc, (year,))["arms"]
            retained = arms["now"]["intersection"]
            hourly = arms["hourly"]["within3h"]
            if 100 * retained < 95 * hourly:
                below_target[year] = retained, hourly
        self.assertEqual(below_target, {"2019": (2801, 2990), "2022": (7084, 7854)})

    def test_device_subset_is_not_an_independent_holdout(self):
        t = study.totals(self.doc, sample=True)
        self.assertEqual(t, study.totals(self.doc, study.EXTRA, True))
        self.assertEqual((t["stations"], t["weeks"], t["episodes"]), (40, 40, 37))
        self.assertEqual(study.totals(self.doc, ("2018",), True)["episodes"], 0)
        for mode, quick in zip(
            ("now", "m10", "h1", "h6"), (35, 34, 34, 8), strict=True
        ):
            a = t["arms"][mode]
            self.assertEqual(
                (a["requests"], a["sent"], a["within3h"]), (333, 469, quick)
            )
        for years in ((), ("2020", "2020"), ("2019",), ("2018", "2019")):
            with self.assertRaises(ValueError):
                study.totals(self.doc, years, True)

    def test_reject_corrupt_baselines_pairing_and_subset(self):
        for path in (
            ("daily", "h1", "within3h"),
            ("first20", "arms", "now", "intersection"),
            ("arms", "m10", "extra"),
            ("arms", "hourly", "requests"),
            ("first20", "counts", "episodes"),
            ("first20", "arms", "now", "sent"),
        ):
            doc = deepcopy(self.doc)
            target = doc["panels"]["2020"]
            for k in path[:-1]:
                target = target[k]
            target[path[-1]] += 1
            with self.subTest(path=path), self.assertRaises(ValueError):
                study.check(doc)

    def test_read_rejects_a_plausible_but_unpinned_intersection(self):
        changed = deepcopy(self.doc)
        changed["panels"]["2020"]["arms"]["now"]["intersection"] += 1
        with patch.object(study, "FILE") as file:
            file.read_bytes.return_value = study.base.canonical(changed)
            with self.assertRaises(ValueError):
                study.read()
