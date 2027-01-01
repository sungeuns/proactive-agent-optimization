"""Compare requests against a separate synthetic, episode-first price replay."""

import random
import shutil
import subprocess
import unittest
from fractions import Fraction
from itertools import pairwise
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_window_priority as new
from tests.test_lantern_latch_pulse_gap_window_recheck_retail import offer

DAY, HOUR = 86400, 3600
POLICIES = ("change", "cautious", "reminder", "history", "recorder", "daily_first")
COUNTS = ("attempts", "duplicates", "late", "timely", "strict", "stable")
# First two std::mt19937(year) draws modulo 64801. Each fixture starts a new
# process, so a single opening in either panel always gets this outage pair.
OUTAGES = {2014: (12868, 23095), 2015: (20875, 49193)}


def oracle(path, year, rate):
    """Single product, intact observations in a day. Input amounts are cents."""
    cap = path[0][1] * rate // 100
    if not all(0 < t - s <= 1800 for (s, _), (t, _) in pairwise(path)):
        raise ValueError("Use continuous observations for this oracle")
    episodes = {}
    low = {}
    for i in range(1, len(path)):
        if path[i][1] <= cap:
            start = low.get(i - 1, i)
            low[i] = start
            episodes.setdefault(start, []).append(i)

    def available(t):
        return any(t + 1 < a or t >= a + 21600 for a in OUTAGES[year])

    views = [
        i
        for i in range(1, len(path))
        if path[i][0] // HOUR != path[i - 1][0] // HOUR and available(path[i][0])
    ]
    trials = {key: [] for key in POLICIES}
    # Current-only arms get exactly the sparse sequence of visible totals.
    for prior, i in pairwise([0, *views]):
        t, total = path[i]
        if total > cap or t + 1 >= DAY:
            continue
        before, old = path[prior]
        if old > cap:
            trials["change"].append(i)
            if t + 1 <= before + 3 * HOUR:
                trials["cautious"].append(i)
            trials["reminder"].append(i)
        elif t >= path[trials["reminder"][-1]][0] + HOUR:
            trials["reminder"].append(i)

    # The first visible hour of each live entry is sufficient for both
    # complete records. A subsequent view cannot make a late entry timely.
    for start, indexes in episodes.items():
        first = next((i for i in views if i in indexes), None)
        if first is None:
            continue
        send = path[first][0] + 1
        if send < DAY and send <= path[start][0] + 3 * HOUR:
            trials["history"].append(first)
            trials["recorder"].append(first)
    trials["daily_first"] = trials["history"][:1]

    # Grade the already generated trials against the full observation path.
    policy = {}
    stable = {arm: set() for arm in POLICIES}
    for arm, attempts in trials.items():
        counts = dict.fromkeys(COUNTS, 0)
        policy[arm] = counts
        counts["attempts"] = len(attempts)
        seen = set()
        for i in attempts:
            start = low[i]
            if start in seen:
                counts["duplicates"] += 1
                continue
            seen.add(start)
            t, amount = path[i]
            if t + 1 > path[start][0] + 3 * HOUR:
                counts["late"] += 1
                continue
            counts["timely"] += 1
            if t + 1 > path[start - 1][0] + 3 * HOUR:
                continue
            after = next((j for j in episodes[start] if path[j][0] >= t + 5), None)
            if after is None:
                continue
            counts["strict"] += 1
            if all(price == amount for _, price in path[i : after + 1]):
                stable[arm].add(start)
        counts["stable"] = len(stable[arm])
    return {
        "entries": len(episodes),
        "reads": len(views),
        "arms": policy,
        "history_only_stable": len(stable["history"] - stable["reminder"]),
        "reminder_only_stable": len(stable["reminder"] - stable["history"]),
    }


@unittest.skipUnless(shutil.which("g++"), "Needs C++17 for local reducer")
class PriorityReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = new.compile_reducer(folder.name)

    def replay(self, rows, year=2014):
        output = subprocess.check_output([self.exe], input=b"".join(rows), timeout=15)
        doc = new.parse(output.decode("ascii"))
        for row in doc.values():
            new.check_period(row)
        return doc[str(year)]

    def compare(self, path, year=2014):
        rows = [
            offer(t, f"{p // 100}.{p % 100:02d}", late=year == 2015) for t, p in path
        ]
        panel = self.replay(rows, year)
        for rate in (99, 95, 90):
            actual = panel["caps"][str(rate)]
            expected = oracle(path, year, rate)
            for key, value in expected.items():
                if key == "arms":
                    for arm, stats in value.items():
                        got = actual[key][arm]
                        self.assertEqual(
                            {k: got[k] for k in COUNTS}, stats, (year, rate, arm)
                        )
                else:
                    self.assertEqual(actual[key], value, (year, rate, key))
        return panel["caps"]["95"]

    def test_later_reminder_can_be_stable_after_first_early_attempt(self):
        # First low view at 3900. At 7200 a new discount is visible but the
        # reminder waits, then observes a stable total at 10800. The earlier
        # history price changes even though the same total returns at 7206.
        path = [
            (3500, 10000),
            (3900, 9000),
            (3905, 9000),
            (5400, 10100),
            (7000, 9000),
            (7200, 9000),
            (7201, 8900),
            (7206, 9000),
            (9000, 9000),
            (10800, 9000),
            (10805, 9000),
        ]
        r = self.compare(path)
        self.assertEqual(r["reminder_only_stable"], 1)
        self.assertEqual(r["history_only_stable"], 0)
        self.assertEqual(r["arms"]["history"]["strict"], 2)
        self.assertEqual(r["arms"]["history"]["stable"], 1)
        # A second price path has the opposite outcome. An entry that is
        # stable at 7205 ends before the reminder can have a second trial.
        r = self.compare(path[:6] + [(7205, 9000), (9000, 10000), (10800, 10000)])
        self.assertEqual(r["history_only_stable"], 1)
        self.assertEqual(r["reminder_only_stable"], 0)

    def test_cooldown_and_observations_at_four_and_five_seconds(self):
        path = [(3400, 10001), (3600, 9500), (3604, 9500)]
        r = self.compare(path, 2015)
        self.assertEqual(r["arms"]["history"]["strict"], 0)
        path.extend(
            [
                (3605, 9500),
                (5400, 9500),
                (7200, 9500),
                (9000, 9500),
                (10800, 9500),
                (12600, 9500),
                (14400, 9500),
            ]
        )
        r = self.compare(path, 2015)
        self.assertEqual(r["arms"]["history"]["stable"], 1)
        # Even the fourth attempt, now beyond the horizon, is a duplicate.
        self.assertEqual(r["arms"]["reminder"]["duplicates"], 3)
        self.assertEqual(r["arms"]["reminder"]["late"], 0)

    def test_daily_first_counts_attempts_before_grading_and_resets_at_midnight(self):
        # A one-observation first low is actionable from the information at
        # 3600. Its later failure of the five-second guard cannot free the slot.
        path = [
            (3500, 10000),
            (3600, 9500),
            (3601, 10000),
            (5400, 10000),
            (7200, 9000),
            (7205, 9000),
        ]
        single = self.compare(path)["arms"]
        self.assertEqual(single["history"]["strict"], 1)
        self.assertEqual(single["daily_first"]["attempts"], 1)
        self.assertEqual(single["daily_first"]["strict"], 0)
        twice = self.replay(
            [offer(shift + t, p // 100) for shift in (0, DAY) for t, p in path]
        )["caps"]["95"]["arms"]
        self.assertEqual(twice["history"]["attempts"], 4)
        self.assertEqual(twice["daily_first"]["attempts"], 2)
        self.assertEqual(twice["daily_first"]["stable"], 0)

    def test_first_visible_hour_after_both_displays_return(self):
        # 2014 overlap is [23095,34468). The first visible hour is 36000.
        for entry in (22500, 25200, 25201, 25202):
            stamps = sorted({*range(21600, 36001, 900), entry, 36005})
            r = self.compare([(t, 10000 if t < entry else 9400) for t in stamps])
            arms = r["arms"]
            self.assertEqual(arms["change"]["late"], int(entry < 25201))
            self.assertEqual(arms["cautious"]["attempts"], 0)
            self.assertEqual(arms["history"]["attempts"], int(entry >= 25201))

    def test_broken_records_stop_and_new_day_restarts(self):
        for interruption in (
            [offer(3500, 95, seller="gone")],
            [offer(3500, 95, flag="yes")],
            [offer(3500, 95, fee=-1)],
            [offer(3500, 95), offer(3500, 90)],
            [offer(5201, 95)],
        ):
            result = self.replay(
                [
                    offer(3400, 100),
                    *interruption,
                    offer(5400, 95),
                    offer(7000, 100),
                    offer(7200, 94),
                    offer(7205, 94),
                    offer(DAY + 3500, 95, fee=5),
                    offer(DAY + 3600, 95),
                    offer(DAY + 3605, 95),
                ]
            )
            self.assertEqual(result["registered"], 2)
            c = result["caps"]["95"]
            self.assertEqual(c["entries"], 1)
            self.assertEqual(c["arms"]["history"]["stable"], 1)

    def test_seeded_price_paths_across_overlapping_and_disjoint_outages(self):
        rng = random.Random(205)
        for i in range(24):
            t = rng.randrange(900)
            path = [(t, 10001)]
            while True:
                t += rng.choice([1, 4, 5, 450, 900, 1800, rng.randint(1, 1800)])
                if t >= DAY:
                    break
                path.append(
                    (t, rng.choice([9000, 9001, 9499, 9500, 9501, 9900, 9901, 10100]))
                )
            with self.subTest(case=i):
                self.compare(path, 2014 + i % 2)

    def test_rank_freezes_before_day_fifteen_even_when_a_prior_leader_disappears(self):
        active = [
            (3500, 100),
            (3600, 95),
            (3605, 95),
            (4000, 96),
            (5400, 95),
            (7200, 95),
            (7205, 95),
        ]
        quiet = [(t, 100) for t, _ in active]
        # First 14 days end at zero-based day 13. A and B tie on one hidden
        # entry. Only A returns. C has its first hidden entry after the split.
        records = [
            ("A", 13, active),
            ("A", 14, active),
            ("B", 13, active),
            ("C", 13, quiet),
            ("C", 14, active),
            ("D", 14, active),
        ]
        rows = [
            offer(day * DAY + t, value, sku=name, seller=name)
            for name, day, path in records
            for t, value in path
        ]
        scored = self.replay(rows)["caps"]["95"]
        for unit in ("seller", "pair"):
            group = scored[unit]
            self.assertEqual(group["eligible"], 3)
            self.assertEqual(group["active"], 2)
            self.assertEqual(group["known"]["strict"], 2)
            self.assertEqual(group["cold"]["strict"], 1)
            cut = group["hidden"]["5"]
            self.assertEqual((cut["slots"], cut["cutoff"], cut["tied"]), (1, 1, 2))
            self.assertEqual(new.selected(cut), Fraction(1, 2))
            self.assertEqual(new.lift(group, cut), Fraction(3, 4))
            self.assertEqual(new.selected(group["frequency"]["5"]), Fraction(2, 3))
            self.assertEqual((cut["success"], cut["border"]), (0, 1))
            self.assertEqual(group["positive"], 2)
            for signal in ("frequency", "changes", "hidden"):
                self.assertEqual(group[signal]["0"]["slots"], 2)
            self.assertEqual(new.selected(group["hidden"]["0"]), 1)
            self.assertEqual(new.selected(group["frequency"]["0"]), Fraction(4, 3))

        # One extra earlier day breaks the tie. A alone now leads, while the
        # two positive scores still give the same number of selection slots.
        earlier = [offer(12 * DAY + t, p, sku="A", seller="A") for t, p in active]
        changed = self.replay(earlier + rows)["caps"]["95"]
        for unit in ("seller", "pair"):
            chosen = changed[unit]["hidden"]
            self.assertEqual(new.selected(chosen["5"]), 1)
            self.assertEqual(chosen["0"]["slots"], 2)
            self.assertEqual((chosen["0"]["success"], chosen["0"]["border"]), (1, 0))
