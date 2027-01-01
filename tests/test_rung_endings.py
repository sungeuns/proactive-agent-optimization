"""Independent cent-by-cent enumeration of one observed public offer."""

import io
import shutil
import unittest
from functools import cache
from tempfile import TemporaryDirectory

from optional import rung_endings as study
from tests.test_patrol_hour import WINDOWS, day_number, histories, row

CALENDARS = {
    "always": list(range(1, 25)),
    "gap8": list(range(9, 25)),
    "every4": [1, 5, 9, 13, 17, 21],
}


@cache
def signal(method, amount):
    # Search for the next permitted ending, including the price itself.
    for value in range(amount, amount + 100):
        if method == "T10" and value % 10 == 0:
            return value
        if method in ("T00", "Tboth") and value % 100 == 0:
            return value
        if method in ("T99", "Tboth") and value % 100 == 99:
            return value
    raise AssertionError("No published ceiling")


@cache
def compatible(method, unit, fee):
    observed = signal(method, unit + fee)
    return [v for v in range(unit, observed + 1) if signal(method, v) == observed]


def exposure(days):
    n = {"observations": 0, "ending00": 0, "ending99": 0, "paid": 0}
    for m in study.METHODS:
        n[m] = {"exact": 0, "paid": 0}
    for day in days:
        for p, f in day[1:]:
            n["observations"] += 1
            n["paid"] += f > 0
            n["ending00"] += (p + f) % 100 == 0
            n["ending99"] += (p + f) % 100 == 99
            for m in study.METHODS:
                if len(compatible(m, p, f)) == 1:
                    n[m]["exact"] += 1
                    n[m]["paid"] += f > 0
    return n


def score(days, hours):
    out = {"atOpen": 0, "reachable": 0}
    for m in study.METHODS:
        out[m] = {
            key: dict.fromkeys(("timely", "found", "checks", "spentEarly"), 0)
            for key in study.RULES
        }
    for day in days:
        total = sum(day[0])
        goal = total - (total + 19) // 20
        if goal == 0:
            continue
        fits = [sum(pair) <= goal for pair in day]
        first = next((t for t in range(1, 25) if fits[t]), 25)
        end = next((t for t in range(first, 25) if not fits[t]), 25)
        visible = [t for t in hours if first <= t < end]
        out["atOpen"] += first in hours
        out["reachable"] += bool(visible)
        for m in study.METHODS:
            for key, op in (("safe", all), ("possible", any)):
                for t in hours:
                    if t >= end:
                        break
                    if op(v <= goal for v in compatible(m, *day[t])):
                        s = out[m][key]
                        s["checks"] += 1
                        s["found"] += t in visible
                        s["spentEarly"] += bool(visible) and t < first
                        s["timely"] += bool(visible) and t == visible[0]
                        break
    return out


@unittest.skipUnless(shutil.which("g++"), "optional research compiler")
class Endings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.compiler = study.compile_reducer(temp.name)

    def panel(self, days, index="1"):
        day = day_number(WINDOWS[index][0]) + 1
        rows = [
            row(index, day, "P", str(i), t, q)
            for i, d in enumerate(days)
            for t, q in enumerate(d, -1)
        ]
        if index == "2":
            rows.reverse()
        data = study.reduce(
            self.compiler, index, io.BytesIO(("\n".join(rows) + "\n").encode("ascii"))
        )
        self.assertEqual(data["paper"], data["full"])
        return data["full"]

    def test_all_cent_endings_and_missed_windows(self):
        days = [d for _, _, d in histories()]
        for i in range(100):
            days.append([(1052 + i, 0)] + [(900, i)] * 3 + [(900 + i, 0)] * 21)
        expected = {k: score(days, times) for k, times in CALENDARS.items()}
        for index in ("1", "2"):
            panel = self.panel(days, index)
            self.assertEqual(panel["exposure"], exposure(days))
            for k in CALENDARS:
                self.assertEqual(panel[k], expected[k])

    def test_disclosure_includes_unaffordable_and_post_cutoff_listings(self):
        days = [
            [(1, 0)] + [(959, 41)] * 24,
            [(1100, 0), (900, 0)] + [(1500, 99)] * 23,
            [(809, 12)] + [(799, 0)] * 24,
        ]
        panel = self.panel(days)
        self.assertEqual(panel["excluded"], 1)
        x = panel["exposure"]
        self.assertEqual(x, exposure(days))
        self.assertEqual(x["observations"], 72)
        self.assertEqual(x["Tboth"], {"exact": 49, "paid": 24})
        self.assertEqual(x["T00"], {"exact": 1, "paid": 0})
        self.assertEqual(x["T99"], {"exact": 24, "paid": 0})

    def test_cent_adjacent_guards_and_early_check(self):
        # Target 999. The 1000 ceiling admits a premature check at 1000.
        # A published 99 ending distinguishes that from the next 999.
        d = [(1052, 0), (949, 51)] + [(949, 50)] * 23
        output = self.panel([d])["always"]
        self.assertEqual(output["T00"]["possible"]["spentEarly"], 1)
        self.assertEqual(output["T00"]["safe"]["checks"], 0)
        for key in ("T99", "Tboth"):
            for rule in study.RULES:
                self.assertEqual(output[key][rule]["timely"], 1)


class Archive(unittest.TestCase):
    def test_linked_prior_policy_validation(self):
        for file in study.load()["files"].values():
            for section in ("paper", "full"):
                panel = file[section]
                self.assertEqual(
                    panel["exposure"]["observations"], 24 * panel["counts"]["complete"]
                )
                for name in CALENDARS:
                    a = panel[name]
                    self.assertLessEqual(a["Tboth"]["safe"]["found"], a["reachable"])


if __name__ == "__main__":
    unittest.main()
