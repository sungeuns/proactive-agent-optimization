"""Compare the private-cursor C++ study to an event-first Python simulation."""

import random
import shutil
import subprocess
import unittest
from copy import deepcopy
from itertools import groupby, pairwise
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_window_overlap as study
from tests.test_lantern_latch_pulse_gap_window_priority_replay import OUTAGES
from tests.test_lantern_latch_pulse_gap_window_recheck_retail import offer
from tools.sale_times import Invalid


def snapshot(points):
    """Generate the two public answers independently by enumerating later prices."""
    raw = points[:-1]
    retained = [p for p in raw if p[1] > max(v for t, v in points if t > p[0])]
    # The first price in the time window may be part of a longer falling run.
    rises = []
    previous = 0
    for price, it in groupby(points, key=lambda p: p[1]):
        plateau = list(it)
        if price > previous and plateau[-1] in retained:
            rises.append(plateau[-1])
        previous = price
    return {"raw": raw, "suffix": retained, "rises": rises}


def episode_totals(points, frames, cap):
    events = {}
    for under, it in groupby(points, key=lambda p: p[1] <= cap):
        run = list(it)
        if under:
            for p in run:
                events[p] = run
    result = {name: dict.fromkeys(study.FIELDS, 0) for name in study.ARMS}
    seen = {name: set() for name in result}
    for prior, now, packet in frames:
        q, value = now
        if q + 1 >= 86400 or value > cap:
            continue
        first = q + 1 - 10800
        current = prior[0] >= first and prior[1] > cap
        top = max(packet["raw"], key=lambda p: (p[1], p[0]), default=(-1, -1))

        def match(rows, previous=prior[0]):
            return any(t >= previous and v > cap for t, v in rows)

        calls = {
            "current": current,
            "rolling": top[1] > cap,
            "gated": current or match([top]),
            "suffix": match(packet["suffix"]),
            "rises": current or match(packet["rises"]),
            "exact": match(packet["raw"]),
        }
        for n in range(1, 5):
            calls["old" + str(n)] = current or match(packet["suffix"][:n])
            calls["new" + str(n)] = current or match(packet["suffix"][-n:])
        run = events[now]
        follow = next((t for t, _ in run if t >= q + 5), None)
        for name, yes in calls.items():
            if not yes:
                continue
            a = result[name]
            a["attempts"] += 1
            identity = run[0]
            if identity in seen[name]:
                a["duplicates"] += 1
                continue
            seen[name].add(identity)
            a["unique"] += 1
            a["hidden"] += prior[1] <= cap
            if follow is None:
                continue
            a["strict"] += 1
            a["hidden_strict"] += prior[1] <= cap
            a["stable"] += all(v == value for t, v in run if q <= t <= follow)
    return {"entries": len({x[0] for x in events.values()}), "arms": result}


def oracle(points, year, gap):
    frames = []
    previous = points[0]
    slots = [next(g) for _, g in groupby(points, key=lambda p: p[0] // gap)]
    for now in slots[1:]:
        q = now[0]
        if any(q + 1 < a or q >= a + 21600 for a in OUTAGES[year]):
            window = [p for p in points if q + 1 - 10800 <= p[0] <= q]
            frames.append((previous, now, snapshot(window)))
            previous = now
    result = {"reads": len(frames), "history": {}, "caps": {}}
    for key in study.HISTORY:
        counts = [len(s[key]) for _, _, s in frames]
        bins = {str(n): counts.count(n) for n in range(5)}
        bins["5+"] = sum(n >= 5 for n in counts)
        result["history"][key] = {
            "maximum": max(counts, default=0),
            "bins": bins,
            "pairs": sum(counts),
            "truncated": {str(n): sum(min(v, n) for v in counts) for n in range(1, 5)},
        }
    for rate in (90, 95, 99):
        result["caps"][str(rate)] = episode_totals(
            points, frames, points[0][1] * rate // 100
        )
    return result


@unittest.skipUnless(shutil.which("g++"), "Needs C++17 for local reducer")
class OverlapReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = study.compile_reducer(folder.name)

    def compare(self, points, year=2014):
        self.assertTrue(all(0 < b[0] - a[0] <= 1800 for a, b in pairwise(points)))
        raw = b"".join(
            offer(t, f"{v // 100}.{v % 100:02d}", late=year == 2015) for t, v in points
        )
        out = subprocess.check_output([self.exe], input=raw, timeout=10)
        r = study.parse(out.decode("ascii"))[str(year)]
        self.assertEqual(r["adjacent"], len(points) - 1)
        for dt in (900, 1800, 3600):
            row = r["schedules"][str(dt)]
            self.assertEqual(row, oracle(points, year, dt), (dt, year, points))
            study.validate(row)
        return r["schedules"]["3600"]

    def test_rolling_duplicates_and_old_max_masks_fresh_return(self):
        for high in (9700, 10000):
            path = [
                (t, v)
                for t, v in (
                    (0, 10000),
                    (1700, 10000),
                    (3500, 10000),
                    (3600, 9500),
                    (3605, 9500),
                    (5400, high),
                    (5405, 9500),
                    (7200, 9500),
                    (7205, 9500),
                    (9000, 9500),
                    (10800, 9500),
                    (10805, 9500),
                )
            ]
            arms = self.compare(path)["caps"]["95"]["arms"]
            self.assertEqual(arms["current"]["unique"], 1)
            self.assertEqual(arms["rolling"]["attempts"], 3)
            self.assertEqual(arms["rolling"]["duplicates"], 1)
            self.assertEqual(arms["gated"]["hidden_strict"], int(high == 10000))
            self.assertEqual(arms["new1"]["strict"], 2)
            self.assertEqual(arms["suffix"]["unique"], 2)

    def test_older_cursor_makes_left_boundary_essential(self):
        for high in (25200, 25201):
            # Both displays unavailable at 7, 8 and 9 h. The high at
            # q+1-3h is evidence even though the run began on a descent.
            path = [
                (21600, 10000),
                (23400, 9900),
                (25199, 9900),
                (high, 9600),
                (25202, 9300),
            ]
            path.extend((s, 9200) for s in range(27000, 36001, 1800))
            path.extend([(36004, 9100), (36005, 9200)])
            arms = self.compare(path)["caps"]["95"]["arms"]
            self.assertEqual(arms["rises"]["strict"], int(high == 25201))
            self.assertEqual(arms["rises"]["stable"], 0)
            self.assertEqual(arms["new1"]["unique"], 0)
            self.assertEqual(arms["old1"]["unique"], int(high == 25201))

    def test_six_peaks_and_capped_suffixes(self):
        path = [(3599, 10000), (3600, 9000)]
        for j in range(6):
            path.extend([(3700 + 100 * j, 9700 - 80 * j), (3720 + 100 * j, 9000)])
        path.extend([(5400, 9000), (7200, 9000), (7205, 9000)])
        result = self.compare(path)
        arms = result["caps"]["95"]["arms"]
        self.assertEqual(result["history"]["suffix"]["maximum"], 7)
        self.assertEqual(arms["old1"]["hidden"], 0)
        self.assertEqual(arms["old2"]["hidden"], 1)
        self.assertEqual(arms["new3"]["hidden"], 0)
        self.assertEqual(arms["new4"]["hidden"], 1)

    def test_four_oldest_and_four_newest_can_both_miss_the_same_peak(self):
        # Four higher, but stale, observations. Four later peaks too low.
        path = [
            (3100, 10000),
            (3200, 9900),
            (3300, 9800),
            (3400, 9700),
            (3600, 9000),
            (3605, 9000),
            (3700, 9600),
            (3800, 9450),
            (3900, 9400),
            (4000, 9300),
            (5400, 9200),
            (7200, 9000),
            (7205, 9000),
        ]
        arms = self.compare(path)["caps"]["95"]["arms"]
        self.assertEqual(arms["old4"]["hidden"], 0)
        self.assertEqual(arms["new4"]["hidden"], 0)
        self.assertEqual(arms["suffix"]["hidden_strict"], 1)

    def test_irregular_times_and_uneven_plateaus(self):
        rng = random.Random(207)
        for year in (2014, 2015):
            for _ in range(60):
                t = rng.randrange(28800)
                v = rng.choice([10000, 10003])
                points = [(t, v)]
                while True:
                    t += rng.choice((1, 4, 5, 1800, rng.randrange(1, 1800)))
                    if t >= 86400:
                        break
                    if rng.random() < 0.45:
                        v = rng.choice([8900, 9000, 9001, 9500, 9501, 9900, 10300])
                    points.append((t, v))
                self.compare(points, year)


class Integrity(unittest.TestCase):
    def test_pinned_panel_and_cross_checks(self):
        data = study.read()
        r = data["panels"]["2014"]["schedules"]["3600"]
        self.assertEqual(r["caps"]["95"]["arms"]["exact"]["strict"], 23879)
        for path in (
            ("history", "suffix", "pairs"),
            ("history", "rises", "bins", "0"),
            ("history", "suffix", "truncated", "3"),
            ("caps", "95", "arms", "rolling", "duplicates"),
            ("caps", "95", "arms", "exact", "hidden"),
            ("caps", "95", "arms", "current", "stable"),
        ):
            copy = deepcopy(data)
            part = copy["panels"]["2014"]["schedules"]["3600"]
            for key in path[:-1]:
                part = part[key]
            part[path[-1]] += (
                r["reads"] * r["history"]["raw"]["maximum"]
                if path[-1] == "pairs"
                else 1
            )
            with self.subTest(field=path), self.assertRaises(Invalid):
                study.check(copy)
