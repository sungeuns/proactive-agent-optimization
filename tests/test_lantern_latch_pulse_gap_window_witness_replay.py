"""Check all sparse schedules against an independent episode-based replay."""

import random
import shutil
import subprocess
import unittest
from itertools import groupby, pairwise
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_window_witness as study
from tests.test_lantern_latch_pulse_gap_window_priority_replay import OUTAGES
from tests.test_lantern_latch_pulse_gap_window_recheck_retail import offer

DAY = 86400
THREE_HOURS = 10800


def first_in_bins(points, seconds):
    for _, bucket in groupby(points, key=lambda row: row[0] // seconds):
        yield next(bucket)


def panels(points, cutoff):
    ends = [points[0], points[-1]]
    yield "ends", ends
    # If the first eligible observation is an endpoint it is already counted.
    first = next(p for p in points if p[0] >= cutoff)
    yield "first", sorted({*ends, first})
    yield "last", sorted({*ends, points[-2]})
    for label, interval in (("half", 1800), ("quarter", 900), ("five", 300)):
        yield label, sorted({*ends, *first_in_bins(points, interval)})
    yield "all", points


def oracle(day, year, gap, rate):
    """One intact daily registration. Reconstruct full runs before sampling."""
    cap = day[0][1] * rate // 100
    episodes = {}
    entries = 0
    before = day[0]  # Opening always exceeds the simulated discount thresholds.
    for under, group in groupby(day, key=lambda row: row[1] <= cap):
        run = list(group)
        if under:
            entries += 1
            for p in run:
                episodes[p] = (before, run)
        else:
            before = run[-1]
    slots = list(first_in_bins(day, gap))
    views = [
        p
        for p in slots[1:]
        if any(p[0] + 1 < t or p[0] >= t + 21600 for t in OUTAGES[year])
    ]
    counts = {"entries": entries, "reads": len(views)}
    for key in ("ends", "first", "last", "half", "quarter", "five", "all"):
        counts[key] = {"intermediate": 0}
        for policy in ("proven", "inferred"):
            counts[key][policy] = {
                "attempts": 0,
                "hidden": 0,
                "late": 0,
                "strict": 0,
                "hidden_strict": 0,
                "stable": 0,
            }
    for old, now in pairwise([day[0], *views]):
        send = now[0] + 1
        if send >= DAY:
            continue
        subset = [p for p in day if old <= p <= now]
        cutoff = send - THREE_HOURS
        for key, seen in panels(subset, cutoff):
            counts[key]["intermediate"] += len(seen) - 2
            if now[1] > cap:
                continue
            # An inferred onset is the last downward crossing of the sampled
            # sequence. A conservative reader needs just one recent peak.
            starts = [b[0] for a, b in pairwise(seen) if a[1] > cap >= b[1]]
            recent_max = max((v for t, v in seen if t >= cutoff), default=0)
            decisions = {
                "inferred": bool(starts) and starts[-1] >= cutoff,
                "proven": recent_max > cap,
            }
            for policy, attempted in decisions.items():
                if not attempted:
                    continue
                s = counts[key][policy]
                s["attempts"] += 1
                s["hidden"] += old[1] <= cap
                before, run = episodes[now]
                s["late"] += send - run[0][0] > THREE_HOURS
                after = next((p for p in run if p[0] >= now[0] + 5), None)
                if after and send - before[0] <= THREE_HOURS:
                    s["strict"] += 1
                    s["hidden_strict"] += old[1] <= cap
                    s["stable"] += all(p[1] == now[1] for p in run if now <= p <= after)
    return counts


@unittest.skipUnless(shutil.which("g++"), "Needs C++17 for the offline replay")
class WitnessReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = study.compile_reducer(tmp.name)

    def replay(self, day, year=2014):
        self.assertTrue(all(0 < b[0] - a[0] <= 1800 for a, b in pairwise(day)))
        self.assertTrue(0 <= day[0][0] <= day[-1][0] < DAY)
        data = b"".join(
            offer(t, f"{p // 100}.{p % 100:02d}", late=year == 2015) for t, p in day
        )
        text = subprocess.check_output([self.exe], input=data, timeout=10).decode()
        panel = study.parse(text)[str(year)]
        self.assertEqual(panel["registered"], 1)
        self.assertEqual(panel["adjacent"], len(day) - 1)
        for interval in (3600, 21600):
            for pct in (99, 95, 90):
                expected = oracle(day, year, interval, pct)
                actual = panel["schedules"][str(interval)][str(pct)]
                self.assertEqual(actual, expected, (year, interval, pct, day))
                study.validate(actual)
        return panel["schedules"]

    def test_recency_boundary_and_repricing_before_follow_up(self):
        # At 06:00 a request at 06:00:01 has cutoff 03:00:01.
        for high in (10800, 10801):
            path = [(9600, 10000), (high, 9700)]
            path += [(t, 9500) for t in range(10802, 21600, 1800)]
            path += [(21600, 9500), (21603, 9400), (21605, 9500)]
            six = self.replay(path)["21600"]["95"]
            self.assertEqual(six["all"]["inferred"]["attempts"], 1)
            self.assertEqual(six["all"]["proven"]["strict"], int(high == 10801))
            self.assertEqual(six["all"]["proven"]["stable"], 0)

    def test_missing_early_low_status_makes_a_late_attempt(self):
        path = [(9000, 10000), (10800, 9500)]
        path += [(t, 9500) for t in range(12600, 21601, 1800)]
        path += [(21605, 9500)]
        six = self.replay(path)["21600"]["95"]
        self.assertEqual(six["ends"]["inferred"]["late"], 1)
        self.assertEqual(six["ends"]["proven"]["attempts"], 0)
        self.assertEqual(six["all"]["inferred"]["attempts"], 0)

    def test_hidden_return_with_five_second_support(self):
        path = [(3599, 10000), (3600, 9500), (5399, 9500), (5400, 9501)]
        path += [(5410, 9500), (7200, 9500), (7205, 9500)]
        hour = self.replay(path)["3600"]["95"]
        self.assertEqual(hour["ends"]["inferred"]["hidden"], 0)
        self.assertEqual(hour["half"]["proven"]["hidden_strict"], 1)
        self.assertEqual(hour["last"]["proven"]["hidden_strict"], 0)
        self.assertEqual(hour["all"]["proven"]["stable"], 2)

    def test_irregular_observations_both_periods(self):
        rng = random.Random(206)
        for year in (2014, 2015):
            for _ in range(64):
                t = rng.randrange(6 * 3600)
                price = rng.choice([10000, 10003])
                day = [(t, price)]
                while True:
                    t += rng.choice((1, 4, 5, 1800, rng.randint(2, 1799)))
                    if t >= DAY:
                        break
                    if rng.randrange(5) < 2:
                        price = rng.choice((9000, 9001, 9500, 9502, 9900, 9901, 10900))
                    day.append((t, price))
                self.replay(day, year)
