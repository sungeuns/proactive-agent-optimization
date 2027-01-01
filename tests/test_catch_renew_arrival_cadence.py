"""Compare scheduled and random checks with exhaustive seven-day calendars."""

import json
import unittest
from hashlib import sha256
from itertools import product
from math import prod

from optional import catch_renew_arrival_cadence as cadence
from optional import catch_renew_arrival_notice as notice

WEEK = range(-7, 0)


def extra_calendars(period, random):
    """Absolute dates keep the phase unchanged across unavailable listings."""
    if not period:
        yield set(), 1
    elif random:
        for selected in product((False, True), repeat=7):
            days = {day for day, on in zip(WEEK, selected, strict=True) if on}
            yield days, (period - 1) ** (7 - len(days))
    else:
        for phase in range(period):
            yield {day for day in WEEK if day % period == phase}, 1


def exhaustive(days, flags, lead, p, q, period, random):
    """Day zero is today. An event is announced before all its reserved dates."""
    status = dict(zip(WEEK, flags, strict=True))
    high = {day for day in WEEK if status[day] == "1"}
    events = {
        day: p if kind == "y" else q for day, kind in enumerate(days, -6) if kind != "-"
    }
    calendars = list(extra_calendars(period, random))
    good = mass = 0
    for active in product((False, True), repeat=len(events)):
        weight = prod(
            odds if on else 1000 - odds
            for odds, on in zip(events.values(), active, strict=True)
        )
        reserved = set()
        for event, on in zip(events, active, strict=True):
            if on:
                reserved.update(range(event - lead, event))
        for extra, count in calendars:
            mass += count * weight
            scheduled = reserved | extra
            if -1 in scheduled and status[-1] != "x" and len(high & scheduled) >= 5:
                good += count * weight
    return good / mass


class CadenceChecks(unittest.TestCase):
    def test_overlap_with_each_gap_and_both_edges_of_notice_window(self):
        # Both extreme event dates can cover only a single day of this week.
        for lead, period, random, gap in product(
            (3, 4, 5), (2, 3, 7, 28), (False, True), range(8)
        ):
            days = "y--n-yy" + "-" * (lead - 2) + "n"
            flags = list("1110111")
            if gap < 7:
                flags[gap] = "x"
            args = days, "".join(flags), lead, 950, 10, period, random
            with self.subTest(args=args):
                self.assertAlmostEqual(
                    cadence.probability(*args), exhaustive(*args), places=13
                )

    def test_without_extra_checks_reproduces_notice_study(self):
        for lead, random, flags, rates in product(
            (3, 4, 5),
            (False, True),
            ("1111111", "x011111", "1111110", "111111x"),
            ((0, 0), (1000, 0), (950, 10), (500, 50), (0, 1000)),
        ):
            args = "yny-nnyynny"[: 6 + lead], flags, lead, *rates
            self.assertAlmostEqual(
                cadence.probability(*args, 0, random),
                notice.probability(*args),
                places=13,
            )

    def test_daily_checks_preserve_missing_and_low_days(self):
        for random in (False, True):
            for flags, expected in (
                ("x011111", 1),
                ("x111110", 1),
                ("111111x", 0),
                ("x011110", 0),
            ):
                self.assertEqual(
                    cadence.probability("yn-----ny-", flags, 4, 950, 10, 1, random),
                    expected,
                )

    def test_no_notices_every_other_day(self):
        # A fixed phase covers at most four days. Independent draws must hit
        # yesterday plus at least four of the other six days.
        args = "-" * 9, "1111111", 3, 950, 10, 2
        self.assertEqual(cadence.probability(*args, False), 0)
        self.assertEqual(cadence.probability(*args, True), (15 + 6 + 1) / 128)

    def test_four_reserved_days_need_one_distinct_older_day(self):
        for period in (2, 3, 4, 5, 7, 14, 21, 28):
            args = "------y---", "1111111", 4, 1000, 0, period
            self.assertAlmostEqual(
                cadence.probability(*args, False), min(3 / period, 1)
            )
            self.assertAlmostEqual(
                cadence.probability(*args, True), 1 - (1 - 1 / period) ** 3
            )

    def test_yesterday_required_but_can_be_below_minimum(self):
        # Yesterday's event covers days -6 through -2. Only a separate check
        # can supply yesterday itself, even with five expensive days on file.
        for random in (False, True):
            for last, expected in (("0", 1 / 3), ("1", 1 / 3), ("x", 0)):
                self.assertAlmostEqual(
                    cadence.probability(
                        "-----y-----", "011111" + last, 5, 1000, 0, 3, random
                    ),
                    expected,
                )

    def test_malformed_calendar_or_probability(self):
        base = ["------y---", "1111111", 4, 950, 10, 3, False]
        for index, value in (
            (0, "------y--"),
            (0, "------Y---"),
            (1, "111111?"),
            (1, "111111"),
            (2, 0),
            (3, 1001),
            (4, -1),
            (5, -1),
            (5, True),
            (6, 1),
        ):
            args = base.copy()
            args[index] = value
            with self.subTest(args=args), self.assertRaises(ValueError):
                cadence.probability(*args)


class CadenceEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = cadence.OUT.read_bytes()
        cls.data = json.loads(cls.raw)
        cls.summary = cls.data["summary"]

    def test_result_bound_to_notice_data_and_plan(self):
        self.assertEqual(sha256(self.raw).hexdigest(), cadence.PIN)
        self.assertEqual(self.data["source"], notice.PIN)
        self.assertEqual(
            self.data["plan"], sha256(cadence.PLAN.read_bytes()).hexdigest()
        )
        self.assertEqual(self.data, cadence.payload())

    def test_union_cost_and_controls_against_previous_experiments(self):
        prior = json.loads(notice.OUT.read_bytes())["summary"]
        panels = notice.cohort.read()["panels"]
        for label, limit in (("1", 5305), ("2", 219)):
            full = panels[label]["cost"]["allYesterday"]["attempted"]
            baseline = {
                d: (cost, hits)
                for kind, d, p, q, cost, hits in prior[label]
                if (kind, p, q) == ("large", 950, 10)
            }
            rows = self.summary[label]
            self.assertEqual(len(rows), 30)
            self.assertEqual(
                {(r[0], r[1]) for r in rows},
                set(product((3, 4, 5), (0, 1, 2, 3, 4, 5, 7, 14, 21, 28))),
            )
            for lead, period, cost, fixed, independent in rows:
                original, verified = baseline[lead]
                if not period:
                    self.assertEqual(
                        (cost, fixed, independent), (original, verified, verified)
                    )
                    continue
                # Remove checks scheduled both by the baseline and the supplement.
                unique = original + full / period - original / period
                self.assertAlmostEqual(cost, unique, delta=0.000011)
                if period == 1:
                    self.assertEqual((cost, fixed, independent), (full, limit, limit))

    def test_four_day_tradeoff_and_joint_target(self):
        totals = {}
        for a, b in zip(self.summary["1"], self.summary["2"], strict=True):
            self.assertEqual(a[:2], b[:2])
            totals[tuple(a[:2])] = tuple(
                round(x + y, 5) for x, y in zip(a[2:], b[2:], strict=True)
            )
        self.assertEqual(totals[4, 3], (1039411.64742, 4921.09589, 3802.01313))
        self.assertEqual(totals[4, 2], (1484902.48557, 5090.96637, 4576.98101))
        for mode in (1, 2):
            passes = {
                pair
                for pair, row in totals.items()
                if row[0] <= 2821375 / 10 and row[mode] >= 5550 * 0.9
            }
            self.assertEqual(passes, {(5, 0), (5, 28)})
