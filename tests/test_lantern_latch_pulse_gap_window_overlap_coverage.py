"""Oracle using actual packet slices, explicit re-registration and day stops."""

import random
import shutil
import subprocess
import unittest
from copy import deepcopy
from itertools import groupby, pairwise
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_window_overlap_coverage as study
from tests.test_lantern_latch_pulse_gap_window_priority_replay import OUTAGES
from tests.test_lantern_latch_pulse_gap_window_recheck_retail import offer
from tools.sale_times import Invalid


def eligible(day, before, now, threshold):
    t, amount = day[now]
    if t + 1 >= 86400 or amount > threshold:
        return None
    if not any(v > threshold and s >= t + 1 - 10800 for s, v in day[before:now]):
        return None
    hidden = int(day[before][1] <= threshold)
    strict = stable = 0
    for at in range(now + 1, len(day)):
        when, v = day[at]
        if v > threshold:
            break
        if when >= t + 5:
            strict = 1
            stable = int(all(n == amount for _, n in day[now : at + 1]))
            break
    return {
        "unique": 1,
        "hidden": hidden,
        "strict": strict,
        "hidden_strict": strict * hidden,
        "stable": stable,
    }


def totals(rows):
    return {k: sum(row[k] for row in rows if row) for k in study.VALUES}


def oracle(day, year, gap):
    starts = [
        next(group)
        for _, group in groupby(range(len(day)), key=lambda j: day[j][0] // gap)
    ]
    reads = [0] + [
        j
        for j in starts[1:]
        if any(day[j][0] + 1 < a or day[j][0] >= a + 21600 for a in OUTAGES[year])
    ]
    frames = list(pairwise(reads))
    actual = {
        str(rate): [eligible(day, b, q, day[0][1] * rate // 100) for b, q in frames]
        for rate in (99, 95, 90)
    }
    result = {
        "reads": len(frames),
        "max_distance": max((q - b for b, q in frames), default=0),
        "caps": {rate: totals(rows) for rate, rows in actual.items()},
        "limits": {},
    }
    for n in (2, 4, 8, 16, 33):
        # Look for the actual cursor in each packet, including unchanged rows.
        missing = [
            i
            for i, (p, q) in enumerate(frames)
            if day[p] not in day[max(0, q + 1 - n) : q + 1]
        ]
        halt = min(missing, default=len(frames))
        result["limits"][str(n)] = {
            "gaps": len(missing),
            "halts": int(bool(missing)),
            "stopped": len(frames) - halt,
            "caps": {
                rate: {
                    "reset": totals([rows[i] for i in missing]),
                    "stop": totals(rows[halt:]),
                }
                for rate, rows in actual.items()
            },
        }
    return result


@unittest.skipUnless(shutil.which("g++"), "Needs a C++17 compiler")
class Coverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = study.compile_reducer(folder.name)

    def compare(self, points, year=2014):
        self.assertTrue(all(0 < b[0] - a[0] <= 1800 for a, b in pairwise(points)))
        body = b"".join(
            offer(t, f"{v // 100}.{v % 100:02d}", late=year == 2015) for t, v in points
        )
        output = subprocess.check_output([self.exe], input=body, timeout=10)
        panel = study.parse(output.decode("ascii"))[str(year)]
        self.assertEqual(panel["registered"], 1)
        for gap in (900, 1800, 3600):
            row = panel["schedules"][str(gap)]
            self.assertEqual(row, oracle(points, year, gap), (year, gap))
            study.validate(row)
        return panel["schedules"]["3600"]

    def test_one_initial_quote_and_no_reads(self):
        empty = self.compare([(100, 10000)])
        self.assertEqual(empty["max_distance"], 0)
        self.assertEqual(empty["reads"], 0)

    def test_limit_includes_current_and_old_prices(self):
        for k in (2, 4, 8, 16, 33):
            for distance in (k - 1, k, k + 1):
                day = [(t, 10000) for t in range(3600 - distance, 3600)]
                day.extend(
                    [
                        (3600, 9400),
                        (3605, 9400),
                        (5400, 9800),
                        (7200, 9400),
                        (7205, 9400),
                    ]
                )
                row = self.compare(day)
                self.assertEqual(row["caps"]["95"]["strict"], 2)
                if k > 3:
                    r = row["limits"][str(k)]
                    self.assertEqual(r["gaps"], int(k <= distance))
                    self.assertEqual(
                        r["caps"]["95"]["reset"]["strict"], int(k <= distance)
                    )
                    self.assertEqual(
                        r["caps"]["95"]["stop"]["strict"], 2 * int(k <= distance)
                    )
                    self.assertEqual(
                        r["caps"]["95"]["stop"]["hidden_strict"], int(k <= distance)
                    )

    def test_gap_without_opportunity_stops_a_later_hidden_event(self):
        day = [(3500, 10000), (3600, 9400)]
        day.extend((t, 9400) for t in range(3700, 7201, 100))
        day.extend([(8800, 9800), (9000, 9400), (10800, 9400), (10805, 9400)])
        r = self.compare(day)["limits"]["33"]
        self.assertEqual((r["gaps"], r["halts"], r["stopped"]), (1, 1, 2))
        self.assertEqual(r["caps"]["95"]["reset"]["unique"], 0)
        self.assertEqual(r["caps"]["95"]["stop"]["hidden_strict"], 1)

    def test_irregular_and_dense_days(self):
        rng = random.Random(1207)
        for year in (2014, 2015):
            for _ in range(36):
                t = rng.randrange(18000)
                day = [(t, rng.choice([10000, 10003]))]
                ceiling = rng.choice((120, 420, 1800))
                while True:
                    t += rng.randint(1, ceiling)
                    if t >= 86400:
                        break
                    day.append((t, rng.choice([9000, 9470, 9500, 9901, 10900])))
                self.compare(day, year)


class Integrity(unittest.TestCase):
    def test_coverage_and_consistency(self):
        current = study.read()
        for path in (
            ("caps", "95", "unique"),
            ("limits", "33", "caps", "95", "stop", "hidden_strict"),
            ("limits", "16", "halts"),
            ("max_distance",),
            ("reads",),
        ):
            doc = deepcopy(current)
            row = doc["panels"]["2014"]["schedules"]["3600"]
            for k in path[:-1]:
                row = row[k]
            row[path[-1]] = 0 if path[-1] == "max_distance" else 10**12
            with self.subTest(field=path), self.assertRaises(Invalid):
                study.check(doc)
