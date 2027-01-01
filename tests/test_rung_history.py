"""Independent one-shot policy oracle on synthetic offers, no archive required."""

import io
import shutil
import unittest
from functools import cache
from itertools import pairwise
from math import ceil
from tempfile import TemporaryDirectory

from optional import rung_history as study
from tests.test_patrol_hour import WINDOWS, day_number, histories, row

HOURS = {"always": range(1, 25), "gap8": range(9, 25), "every4": range(1, 25, 4)}


@cache
def compatible(unit, fee, step, total):
    # Enumerate all non-negative shipping charges consistent with each
    # synthetic seller signal, without computing either interval endpoint.
    def signal(candidate):
        return ceil((candidate + (unit if total else 0)) / step)

    match = signal(fee)
    return [unit + f for f in range(fee + step + 1) if signal(f) == match]


def allowed(day, budget, t, previous, method, step=0):
    unit, fee = day[t]
    if unit > budget:
        return False
    if method == "price":
        return True
    if method == "free":
        return fee == 0
    if method == "changed":
        return day[previous][0] != unit
    if method == "feeChange":
        return any(a[1] != b[1] for a, b in pairwise(day[previous : t + 1]))
    if method == "stamp":
        return unit + day[0][1] <= budget or any(
            row[1] != day[0][1] for row in day[1 : t + 1]
        )
    if method == "exact":
        return unit + fee <= budget
    amounts = compatible(unit, fee, step, method.startswith("total"))
    rule = all if method.endswith("Safe") else any
    return rule(x <= budget for x in amounts)


def empty():
    return {"checks": 0, "timely": 0, "found": 0, "spentEarly": 0}


def oracle(days, dollar):
    out = {"size": 0, "excluded": 0, "firsts": 0}
    for name in HOURS:
        out[name] = {
            "reachable": 0,
            "atOpen": 0,
            **{m: empty() for m in study.METHODS},
            "steps": {s: {m: empty() for m in study.RULES} for s in study.STEPS},
        }
    for day in days:
        budget = sum(day[0]) - ceil(sum(day[0]) / 20)
        if dollar:
            budget -= budget % 100
        if not budget:
            out["excluded"] += 1
            continue
        out["size"] += 1
        fits = [t for t in range(1, 25) if sum(day[t]) <= budget]
        first = min(fits, default=25)
        out["firsts"] += bool(fits)
        end = next((t for t in range(first, 25) if t not in fits), 25)
        for name, hours in HOURS.items():
            series = out[name]
            visible = sorted(set(hours).intersection(range(first, end)))
            series["reachable"] += bool(visible)
            series["atOpen"] += first in hours
            all_methods = [(m, 0, series[m]) for m in study.METHODS]
            all_methods.extend(
                (m, int(s), entry)
                for s, rules in series["steps"].items()
                for m, entry in rules.items()
            )
            for method, width, result in all_methods:
                for prev, t in pairwise([0, *hours]):
                    if t >= end or not allowed(day, budget, t, prev, method, width):
                        continue
                    result["checks"] += 1
                    result["found"] += t in visible
                    if visible:
                        result["timely"] += t == visible[0]
                        result["spentEarly"] += t < visible[0]
                    break
    return out


@unittest.skipUnless(shutil.which("g++"), "optional C++17 compiler")
class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.binary = study.compile_reducer(temp.name)

    def run_days(self, days, index="1", at_start=False):
        date = day_number(WINDOWS[index][0]) + int(not at_start)
        lines = [
            row(index, date, "A", "S" + str(i), t, q)
            for i, day in enumerate(days)
            for t, q in enumerate(day, -1)
        ]
        if index == "2":
            lines.reverse()
        data = study.reduce(
            self.binary, index, io.BytesIO(("\n".join(lines) + "\n").encode("ascii"))
        )
        if at_start:
            self.assertEqual(data["paper"]["counts"]["anchors"], 0)
        else:
            self.assertEqual(data["paper"], data["full"])
        return data["full"]

    def test_all_methods_windows_rounding_and_exclusions(self):
        days = [d for _, _, d in histories()]
        days += [
            [(1, 0)] * 25,
            [(105, 0)] * 25,
            [(106, 0)] + [(99, 1)] * 24,
            [(1003, 50), (951, 50)] + [(951, 49)] * 23,
            [(1106, 0), (1025, 0), (1106, 0)] + [(980, 0)] * 22,
            [(900, 200)] * 7 + [(1200, 0), (900, 200)] + [(880, 200)] * 16,
            [(1000, 51)] * 24 + [(900, 50)],
        ]
        for charge in (0, 1, 9, 10, 11, 99, 100, 101, 499, 500, 501):
            days.append([(1000, 599)] + [(1100, charge)] * 7 + [(990, charge)] * 17)
        expected = {k: oracle(days, k == "dollar") for k in study.TARGETS}
        for index in ("1", "2"):
            full = self.run_days(days, index)
            self.assertEqual(full["counts"]["complete"], len(days))
            for target in study.TARGETS:
                self.assertEqual(full[target], expected[target])

    def test_fee_rounding_not_equivalent_to_aligned_total_rounding(self):
        # Budget 1000. 951+50 fails and 951+49 succeeds. In both cases
        # shipping rounds up to 100, while rounded totals differ.
        d = [(1003, 50), (951, 50)] + [(951, 49)] * 23
        for goal in study.TARGETS:
            result = self.run_days([d])[goal]["always"]
            rules = result["steps"]["100"]
            self.assertEqual(rules["totalSafe"], result["exact"])
            self.assertEqual(rules["totalPossible"], result["exact"])
            self.assertEqual(rules["feeSafe"], empty())
            self.assertEqual(
                rules["feePossible"], {**empty(), "checks": 1, "spentEarly": 1}
            )
            self.assertEqual(result["stamp"]["timely"], 1)

    def test_first_interval_closed_before_stricter_goal_and_no_future_cost(self):
        # A cent budget of 1050 enters, exits, then enters again below 1000.
        d = [(1106, 0), (1025, 0), (1106, 0)] + [(980, 0)] * 22
        out = self.run_days([d], at_start=True)
        original = out["cent"]
        strict = out["dollar"]
        self.assertEqual(original["always"]["steps"]["100"]["totalSafe"], empty())
        self.assertEqual(original["gap8"]["price"], empty())
        self.assertEqual(strict["gap8"]["exact"]["found"], 1)
        self.assertEqual(strict["always"]["exact"]["found"], 1)

    def test_a_stricter_first_run_can_close_and_reopen_inside_a_wider_one(self):
        # Offline at 1..3 UTC. The stricter target is met at 1, then at 4.
        # Only the wider cent target sees both times as one continuous run.
        d = [(1106, 0), (1106, 0), (980, 0), (1020, 0), (1020, 0)] + [(980, 0)] * 20
        out = self.run_days([d])
        self.assertEqual(out["cent"]["every4"]["steps"]["100"]["totalSafe"]["found"], 1)
        self.assertEqual(out["dollar"]["every4"]["reachable"], 0)


class Archived(unittest.TestCase):
    def test_both_files_against_prior_hourly_panels(self):
        for file in study.load()["files"].values():
            for panel in (file["full"], file["paper"]):
                for calendar in HOURS:
                    whole = panel["dollar"][calendar]
                    for width in ("10", "100"):
                        rules = whole["steps"][width]
                        self.assertEqual(rules["totalPossible"], whole["exact"])
                        self.assertEqual(rules["totalSafe"], whole["exact"])


if __name__ == "__main__":
    unittest.main()
