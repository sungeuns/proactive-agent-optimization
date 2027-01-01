"""Independent clock ranking, causal window and direct observation controls."""

import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_rhythm as study

WEEK, DAY = 604800, 86400


def station(opening, *items):
    return (
        [
            study.base.ENROLL,
            study.base.START,
            *(study.base.START + t for t, _ in items),
        ],
        [120, opening, *(price for _, price in items)],
    )


def rank(samples, k):
    """Explicitly find the first available check, including next day's checks."""
    scores = []
    for hour in range(24 // k):
        checks = [h * 3600 + 1800 for h in range(hour, 48, 24 // k)]
        waits = []
        for sample in samples:
            t = sample % DAY
            waits.append(next(check for check in checks if check >= t) - t)
        scores.append(
            (sum(w > 10800 for w in waits), sum(waits), abs(hour - 12 // k), hour)
        )
    return min(scores)[-1]


def direct(times, prices, checks):
    active = None
    observed = {}
    snapshots = {}
    previous = prices[0]
    i = 0
    for t in checks:
        while i + 1 < len(times) and times[i + 1] <= t:
            i += 1
            if prices[i] > 100:
                active = None
            elif prices[i - 1] > 100:
                active = times[i]
        if active is not None:
            observed.setdefault(active, t)
            if previous > 100:
                snapshots.setdefault(active, t)
        previous = prices[i]
    result = {}
    for name, found in (("found", observed), ("current", snapshots)):
        prefix = "" if name == "found" else "current_"
        result[name] = len(found)
        result["within3h" if name == "found" else "current3h"] = sum(
            t - start <= 10800 for start, t in found.items()
        )
        result[prefix + "ended"] = sum(start != active for start in found)
        result[prefix + "ended3h"] = sum(
            t - start <= 10800 and start != active for start, t in found.items()
        )
    return result


class Rhythm(unittest.TestCase):
    def test_window_contains_previous_four_complete_weeks_only(self):
        items = []
        for week in range(24):
            items.extend(((week * WEEK + week + 1, 99), (week * WEEK + 100, 110)))
        calls = []
        original = study.helper.choose

        def record(samples, k):
            calls.append((tuple(samples), k))
            return original(samples, k)

        panel = study.blank()
        with patch.object(study.helper, "choose", side_effect=record):
            study.batch(panel, [station(110, *items)])
        self.assertEqual(len(calls), 120)
        for i in range(20):
            for samples, k in calls[6 * i : 6 * (i + 1)]:
                self.assertEqual(samples, tuple(range(i + 1, i + 5)))
                self.assertIn(k, study.BUDGETS)
        counts = panel["counts"]
        self.assertEqual(
            (counts["weeks"], counts["warmup"], counts["episodes"]), (20, 4, 20)
        )
        self.assertEqual(
            (counts["private_samples"], counts["public_samples"]), (80, 80)
        )

    def test_crossing_filter_boundary_and_simultaneous_hits(self):
        one = station(110, (10, 109), (20, 100), (21, 98), (40, 110), (WEEK, 99))
        samples, episodes = study.observations([one, one], 0)
        self.assertEqual(samples[0], [10, 20, 21, WEEK] * 2)
        self.assertEqual(samples[1], [20, WEEK] * 2)
        self.assertEqual(len(episodes), 4)
        self.assertEqual(study.observations([one, one], 1), (([], []), []))

    def test_each_uniform_grid_and_fixed_budget_through_outages(self):
        for week in range(4, 24):
            for k in study.BUDGETS:
                for h in range(24 // k):
                    for outage in (True, False):
                        checks = [
                            day * DAY + hour * 3600 + 1800
                            for day in range(7)
                            if not outage or (7 * week + day) % 5 != 2
                            for hour in range(h, 24, 24 // k)
                        ]
                        self.assertEqual(
                            study.ticks(week, k, h, outage), (*checks, WEEK)
                        )

    def test_rollover_fallback_and_prior_clock_selection(self):
        for samples in (
            [],
            [0],
            [WEEK],
            [DAY - 1, 1799, 1800],
            [1801, 10 * 3600, 10 * 3600, DAY + 1700],
        ):
            prior = [([], [])] * 3 + [(samples, [])]
            panel = study.blank()
            choices = study.select(panel, prior)
            for k in study.BUDGETS:
                self.assertEqual(choices[k]["public"], rank(samples, k))
                self.assertEqual(choices[k]["private"], 12 // k)
            self.assertEqual(panel["counts"]["private_empty"], 1)

    def test_all_short_paths_vs_direct_poll_order_and_three_hour_boundary(self):
        times = [0, 1, 2, WEEK - 10801, WEEK - 10800, WEEK]
        for prices in product((99, 100, 101), repeat=len(times)):
            item = station(prices[0], *zip(times[1:], prices[1:], strict=True))
            _, episodes = study.observations([item], 0)
            for checks in ((WEEK,), (1, 10801, WEEK), (2, WEEK - 10800, WEEK)):
                arm = dict.fromkeys(study.FIELDS, 0)
                study.evaluate(arm, episodes, checks)
                self.assertEqual(arm, direct(times, prices, checks))

    def test_hindsight_uses_one_phase_for_the_pooled_evaluation(self):
        panels = {"a": study.blank(), "b": study.blank()}
        for name, hits in (("a", 10), ("b", 8)):
            panels[name]["counts"]["weeks"] = 1
            fixed = panels[name]["rows"]["1"]["ok"]["fixed"]
            fixed[1 if name == "a" else 2]["within3h"] = hits
            fixed[4]["within3h"] = 7
            fixed[4]["found"] = 9
        pooled = study.totals({"panels": panels}, selected=("a", "b"))
        self.assertEqual(pooled["arms"]["hindsight"]["within3h"], 14)
        self.assertEqual(pooled["arms"]["hindsight"]["phase_counts"][4], 2)

    def test_pinned_counts_and_equal_cost_across_budgets(self):
        doc = study.read()
        expected = {
            1: (1696, 5186, 11114, 9443, 9992),
            2: (6757, 3683, 11465, 10081, 10503),
            4: (10315, 12390, 14327, 13553, 12427),
        }
        keys = ("first", "mid", "public", "private", "hindsight")
        for k in study.BUDGETS:
            r = study.totals(doc, k)
            self.assertEqual(
                (r["episodes"], r["ended"], r["close"], r["warmup"]),
                (22486, 7066, 15420, 7940),
            )
            self.assertEqual((r["public_empty"], r["private_empty"]), (0, 4837))
            self.assertEqual((r["requests"], r["failed"]), (14940 * (7 * k + 1), 0))
            self.assertEqual(
                tuple(r["arms"][key]["within3h"] for key in keys), expected[k]
            )
            lost = study.totals(doc, k, True)
            self.assertEqual(
                (lost["requests"], lost["failed"]), (r["requests"], 20916 * k)
            )
            for name, arm in r["arms"].items():
                self.assertEqual(
                    (len(arm["phase_counts"]), sum(arm["phase_counts"])),
                    (24 // k, 14940),
                )
                self.assertGreaterEqual(arm["found"], arm["within3h"])
                self.assertGreaterEqual(arm["within3h"], lost["arms"][name]["within3h"])
                self.assertEqual(arm["found"] - arm["ended"], 15420)
        daily = study.totals(doc)["arms"]
        self.assertEqual(
            (
                daily["public"]["found"],
                daily["public"]["current"],
                daily["public"]["current3h"],
            ),
            (21775, 19821, 9445),
        )
        self.assertEqual(daily["hindsight"]["phase_counts"][10], 14940)

    def test_invalid_claims_are_rejected(self):
        doc = study.read()
        for keys in (
            ("counts", "warmup"),
            ("counts", "private_empty"),
            ("rows", "1", "outage", "requests"),
            ("rows", "2", "ok", "failed"),
            ("rows", "4", "phase_counts", "public", 0),
            ("rows", "4", "ok", "private", "within3h"),
            ("rows", "1", "ok", "fixed", 10, "current_ended3h"),
        ):
            bad = deepcopy(doc)
            target = bad["panels"]["2023"]
            for key in keys[:-1]:
                target = target[key]
            target[keys[-1]] = 10**8
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                study.check(bad)
