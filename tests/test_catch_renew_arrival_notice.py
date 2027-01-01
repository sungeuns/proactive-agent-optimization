"""Forward, independent enumeration of the notice combinations on short calendars."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from itertools import product
from math import prod

from optional import catch_renew_arrival_notice as study


def draws(odds):
    """List independent notice selections. An absent transition cannot send one."""
    for flags in product((False, True), repeat=len(odds)):
        weight = prod(
            chance if selected else 1000 - chance
            for chance, selected in zip(odds, flags, strict=True)
        )
        if weight:
            yield flags, weight


def enumerate_window(days, flags, lead, p, q):
    # Index zero is an event six days before today. It covers only the oldest
    # observed date inside this week. Event index six is today's transition.
    odds = [{"y": p, "n": q, "-": 0}[c] for c in days]
    good = 0
    for selected, weight in draws(odds):
        covered = set()
        for event, on in enumerate(selected):
            if on:
                covered.update(range(event - lead + 1, event + 1))
        if (
            6 in covered
            and flags[6] != "x"
            and sum(i in covered and val == "1" for i, val in enumerate(flags)) >= 5
        ):
            good += weight
    return good / 1000 ** len(days)


def enumerate_calendar(prices, family, lead, p, q):
    """Compute both expectations on the actual time axis, including failed checks."""
    first = next(i for i, x in enumerate(prices) if x is not None)
    cap = prices[first] * 95 // 100
    minimum = (prices[first] * 5 + 99) // 100
    transitions = {}
    goals = []
    for t in range(first + 1, len(prices)):
        now, prev = prices[t], prices[t - 1]
        if now is None or prev is None:
            continue
        match = now < prev and (family == "lower" or 100 * (prev - now) >= 5 * prev)
        transitions[t] = p if match else q
        if now <= cap < prev and t >= first + 7:
            prior = prices[t - 7 : t]
            if None not in prior and sum(x - now >= minimum for x in prior) >= 5:
                goals.append(t)
    attempts = hits = 0
    for selected, weight in draws(list(transitions.values())):
        scheduled = set()
        for active, event in zip(selected, transitions, strict=True):
            if active:
                scheduled.update(range(max(1, event - lead), event))
        tried = {d for d in scheduled if prices[d - 1] is not None}
        stored = {d for d in tried if prices[d] is not None}
        attempts += weight * len(tried)
        for t in goals:
            hits += weight * int(
                t - 1 in stored
                and sum(
                    t - 7 <= d < t and prices[d] - prices[t] >= minimum for d in stored
                )
                >= 5
            )
    return attempts / 1000 ** len(transitions), hits / 1000 ** len(transitions)


def collect(series):
    out = {
        f: {d: {"hits": Counter(), "cost": Counter()} for d in study.LEAD}
        for f in study.FAMILY
    }
    days = [
        {key: x for key, x in enumerate(values) if x is not None}
        for values in zip(*series, strict=True)
    ]
    study.collect(out, days)
    return out


class NoticeProbabilities(unittest.TestCase):
    def test_overlap_and_each_missing_slot(self):
        for lead in (3, 4, 5):
            events = "yny-nnyyny-"[: 6 + lead]
            for missing in range(8):
                flags = list("1110111")
                if missing < 7:
                    flags[missing] = "x"
                flags = "".join(flags)
                self.assertAlmostEqual(
                    study.probability(events, flags, lead, 950, 10),
                    enumerate_window(events, flags, lead, 950, 10),
                    places=13,
                )

    def test_single_notice_covers_five_days_together(self):
        self.assertEqual(study.probability("------y----", "1111111", 5, 800, 0), 0.8)
        self.assertEqual(study.probability("------y---", "1111111", 4, 800, 0), 0)
        self.assertEqual(study.probability("------n----", "1111111", 5, 0, 10), 0.01)

    def test_yesterday_mandatory_even_when_low(self):
        for flags, expected in (
            ("111111x", 0),
            ("1111110", 1),
            ("x111110", 1),
            ("xx11110", 0),
        ):
            self.assertEqual(study.probability("y" * 11, flags, 5, 1000, 0), expected)
        self.assertEqual(study.probability("----y------", "1111111", 5, 1000, 0), 0)

    def test_event_tomorrow_already_scheduled(self):
        # A notice for tomorrow overlaps four older days. Earlier coverage
        # can fill a fifth without receiving a notice for today.
        self.assertAlmostEqual(
            study.probability("-y-----y---", "1111111", 5, 500, 0), 0.25
        )

    def test_calendar_union_counts_failed_checks(self):
        # A missing quote on day 2 incurs a wasted check. Day 3 cannot be
        # checked because day 2 has no quote. Two later declines overlap.
        prices = [100, 100, None, 100, 95, 90]
        data = collect([prices])
        self.assertEqual(study.summarize(data["large"][5], 1000, 0, 5), [3, 0])
        self.assertEqual(study.summarize(data["lower"][5], 0, 0, 5), [0, 0])

    def test_independent_calendar_and_merchant_scopes(self):
        series = [
            [100, 100, 100, 100, 100, 100, 100, 95, 101, 94, 99],
            [None, 100, 100, 100, 100, 100, 100, 96, 95, 102, 95],
            [100, None, 100, 100, 100, 100, 100, 100, 96, 95, 92],
        ]
        counters = collect(series)
        for family, lead in product(study.FAMILY, study.LEAD):
            for p, q in ((1000, 0), (950, 10), (500, 50), (0, 1000)):
                expected = [
                    round(sum(x), 5)
                    for x in zip(
                        *(enumerate_calendar(s, family, lead, p, q) for s in series),
                        strict=True,
                    )
                ]
                observed = study.summarize(counters[family][lead], p, q, lead)
                for a, b in zip(observed, expected, strict=True):
                    self.assertAlmostEqual(a, b, delta=0.000011)

    def test_exactly_five_percent(self):
        for final, large in ((96, 0), (95, 5), (94, 5)):
            groups = collect([[100] * 7 + [final]])
            self.assertEqual(study.summarize(groups["large"][5], 1000, 0, 5)[0], large)
            self.assertEqual(study.summarize(groups["lower"][5], 1000, 0, 5)[0], 5)

    def test_bad_histogram_keys(self):
        for days, flags in (
            ("yn", "1111111"),
            ("n" * 11, "111111"),
            ("n" * 11, "11111-1"),
            ("L" * 11, "1111111"),
        ):
            with self.assertRaises(ValueError):
                study.probability(days, flags, 5, 950, 10)


class NoticeEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = study.OUT.read_bytes()
        cls.data = json.loads(cls.raw)

    def test_digest_and_full_result(self):
        self.assertEqual(sha256(self.raw).hexdigest(), study.PIN)
        self.assertEqual(self.data, study.payload(self.data["histograms"]))
        self.assertEqual(self.data["source"], study.cohort.PIN)
        self.assertEqual(self.data["reservations"], study.cohort.RES_PIN)

    def test_missing_observation_never_recovered_by_extra_notices(self):
        baseline = study.cohort.read()["panels"]
        self.assertEqual(
            sum(x["cost"]["allYesterday"]["attempted"] for x in baseline.values()),
            2821375,
        )
        for key, total, maximum in (("1", 5327, 5305), ("2", 223, 219)):
            rows = self.data["summary"][key]
            self.assertEqual(len(rows), 96)
            self.assertEqual(baseline[key]["requests"]["initial"]["qualified"], total)
            self.assertEqual(
                baseline[key]["requests"]["initial"]["arms"]["allYesterday"][
                    "confirmed"
                ],
                maximum,
            )
            self.assertTrue(all(0 <= r[-1] <= maximum for r in rows))
            self.assertEqual(
                [r[-1] for r in rows if r[:3] == ["lower", 5, 1000]], [maximum] * 4
            )

    def test_controls_and_main_estimates(self):
        panels = self.data["summary"]
        for keys, attempts, hits in (
            (["lower", 5, 1000, 0], 251021, 5524),
            (["large", 5, 1000, 0], 85340, 5357),
            (["lower", 5, 950, 10], 331902.88751, 5260.97843),
            (["large", 5, 950, 10], 178880.93905, 5086.84518),
        ):
            rows = [
                row for group in panels.values() for row in group if row[:4] == keys
            ]
            self.assertEqual(len(rows), 2)
            self.assertAlmostEqual(sum(r[4] for r in rows), attempts, places=5)
            self.assertAlmostEqual(sum(r[5] for r in rows), hits, places=5)

    def test_tampered_count(self):
        data = deepcopy(self.data["histograms"])
        data["1"]["large"]["5"]["cost"]["00"] += 1
        with self.assertRaises(ValueError):
            study.payload(data)
