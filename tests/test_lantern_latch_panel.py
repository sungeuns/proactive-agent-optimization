"""Independent first-interval classifications for the historical delay panel."""

import io
import shutil
import unittest
from collections import Counter
from copy import deepcopy
from itertools import product
from tempfile import TemporaryDirectory

from optional import lantern_latch_panel as study
from tests.test_patrol_hour import WINDOWS, day_number, first_run, histories, limit, row


def outcomes(days, delay):
    counts = Counter(dict.fromkeys(study.OUTCOMES + study.DETAIL, 0))
    for day in days:
        window = first_run(day, 5)
        if not window:
            continue
        first = min(window)
        target = first + delay
        if target >= 24:
            counts["expired"] += 1
            continue
        path = day[first + 1 : target + 2]
        old, new = path[0], path[-1]
        fits = sum(new) <= limit(day, 5)
        counts["unchanged"] += len(set(path)) == 1
        counts["peakAllowed"] += target in window
        if old[0] == new[0] and old[1] != new[1]:
            counts["feeOnly"] += 1
            counts["feeAbove"] += not fits
        if not fits:
            counts["above"] += 1
        elif target not in window:
            counts["returnedSame" if sum(new) == sum(old) else "returnedOther"] += 1
        elif sum(new) == sum(old):
            counts["same"] += 1
        else:
            counts["cheaper" if sum(new) < sum(old) else "dearer"] += 1
    return dict(counts)


@unittest.skipUnless(shutil.which("g++"), "optional research compiler")
class Reprice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.binary = study.compile_reducer(temp.name)

    def score(self, days, index="1"):
        day = day_number(WINDOWS[index][0]) + 1
        records = [
            row(index, day, "P", str(seller), t, item)
            for seller, history in enumerate(days)
            for t, item in enumerate(history, -1)
        ]
        if index == "2":
            records.reverse()
        data = study.reduce(
            self.binary, index, io.BytesIO(("\n".join(records) + "\n").encode())
        )
        self.assertEqual(data["full"], data["paper"])
        return data["full"]

    def test_all_start_hours_and_all_four_step_paths(self):
        days = [d for _, _, d in histories()]
        # Includes equal totals with changed unit and freight, and one-cent exits.
        choices = ((900, 49), (900, 50), (900, 51), (950, 0), (930, 0))
        for steps in product(choices, repeat=4):
            days.append([(1001, 0), (900, 50), *steps] + [(1001, 0)] * 19)
        for index in ("1", "2"):
            got = self.score(days, index)
            self.assertEqual(got["counts"]["complete"], len(days))
            for k in study.DELAYS:
                self.assertEqual(got[k], outcomes(days, int(k)))

    def test_return_at_same_amount_is_a_separate_event(self):
        days = [
            [(1000, 0), (900, 50), (900, 51), (900, 50)] + [(900, 50)] * 21,
            [(1000, 0), (900, 50), (900, 45), (940, 10)] + [(900, 50)] * 21,
            [(1000, 0), (900, 50), (900, 45), (900, 40)] + [(900, 50)] * 21,
            [(1000, 0)] * 24 + [(900, 0)],
        ]
        table = self.score(days)
        self.assertEqual(table["1"]["feeAbove"], 1)
        self.assertEqual(table["2"]["returnedSame"], 1)
        self.assertEqual(table["2"]["expired"], 1)
        result = study.policies(table["2"])
        for key, values in {
            "cached": (1, 2, 1),
            "unchanged": (0, 0, 4),
            "equal": (1, 1, 2),
            "current": (2, 1, 1),
            "continuous": (2, 0, 2),
        }.items():
            self.assertEqual(
                result[key], dict(zip(("valid", "wrong", "held"), values, strict=True))
            )


class Evidence(unittest.TestCase):
    def test_reference_denominators_and_conservation(self):
        evidence = study.load()
        first = evidence["files"]["1"]
        prior = study.source.load()["files"]["1"]
        for metric in ("expired", "same", "peakAllowed", "feeAbove", "unchanged"):
            damaged = deepcopy(first)
            damaged["full"]["2"][metric] = -1
            with self.assertRaises(ValueError):
                study.check(damaged, prior)
        for file in evidence["files"].values():
            for scope in ("full", "paper"):
                sizes = file[scope]["counts"]
                for k in study.DELAYS:
                    choices = study.policies(file[scope][k])
                    for policy in choices.values():
                        self.assertEqual(sum(policy.values()), sizes["hits"])
                    self.assertLessEqual(
                        choices["cached"]["valid"], choices["continuous"]["valid"]
                    )
