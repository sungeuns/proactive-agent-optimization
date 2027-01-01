import json
import unittest
from itertools import pairwise, product
from unittest.mock import patch

from optional import catch_renew_choice_data as lab


def actions(times, values, minimum=1, delay=10):
    events, stopped = lab.timeline((times, times, values), 0)
    counts = dict.fromkeys(lab.KEYS, 0)
    lab.score(events, minimum, delay, counts)
    return counts, stopped


def minute_by_minute(times, values, minimum, delay):
    """Small independent oracle for normalized histories beginning at midnight."""
    base = values[0]
    stop = min([lab.DAY] + [t for t, v in zip(times, values) if not v])
    eligible = [
        i
        for i, (t, v) in enumerate(zip(times, values))
        if t < stop and v <= base - minimum
    ]
    clean = {}
    saw_rise = False
    for now in range(60, stop, 60):
        i = max(i for i, t in enumerate(times) if t < now)
        if values[i] > base:
            saw_rise = True
        elif now + delay < stop and not any(now <= t <= now + delay for t in times):
            clean[i] = {"sampled": saw_rise, "ordered": max(values[: i + 1]) > base}
    saves = [i for i in clean if i in eligible]
    result = dict.fromkeys(lab.KEYS, 0)
    result["possible"] = int(bool(eligible))
    result["signup"] = int(bool(saves))
    result["laterQuote"] = int(bool(saves) and saves[0] != eligible[0])
    result["repeated"] = int(len(saves) > 1)
    for arm in lab.ARMS:
        eligible_after_high = [i for i in saves if clean[i][arm]]
        result[arm + "Gated"] = int(bool(eligible_after_high))
        result[arm + "GatedFirst"] = int(bool(saves) and clean[saves[0]][arm])
        price_returns = [i for i in clean if clean[i][arm]]
        if not price_returns:
            continue
        chosen = price_returns[0]
        if chosen in saves:
            result[arm + ("First" if chosen == saves[0] else "Later")] = 1
        else:
            result[arm + ("Equal" if values[chosen] == base else "Small")] = 1
            result[arm + "WrongBeforeSaving"] = int(bool(saves) and chosen < saves[0])
    return result, stop < lab.DAY


class ChoiceData(unittest.TestCase):
    def test_signup_freshness_and_midnight(self):
        week = lab.archive.price.WEEK
        self.assertIsNone(lab.timeline(([], [], []), 0))
        self.assertIsNone(lab.timeline(([1], [1], [90]), 0))
        self.assertIsNone(lab.timeline(([-week - 1], [-week - 1], [90]), 0))
        self.assertIsNone(lab.timeline(([-1], [-1, 0], [90, 0]), 0))
        self.assertEqual(lab.timeline(([-week], [-week], [90]), 0), ([], False))
        self.assertEqual(
            lab.timeline(([-4, 0, 1], [-4, 0, 1], [80, 100, 90]), 0),
            ([(10, lab.DAY - 60, False, False)], False),
        )
        c, stopped = actions([0, lab.DAY - 60, lab.DAY], [100, 90, 0])
        self.assertFalse(stopped)
        self.assertEqual((c["possible"], c["signup"]), (1, 0))
        c, _ = actions([0, lab.DAY], [100, 80])
        self.assertEqual(c["possible"], 0)

    def test_stop_before_restock_and_at_verification(self):
        for t in (2, 60, 70, 71):
            c, stopped = actions([0, 1, t, t + 1], [100, 90, 0, 80])
            self.assertTrue(stopped)
            self.assertEqual((c["possible"], c["signup"]), (1, int(t > 70)))
        c, stopped = actions([0, 1, 2], [100, 0, 80])
        self.assertTrue(stopped)
        self.assertEqual(c["possible"], 0)

    def test_first_action_is_consumed_by_an_equal_return(self):
        c, _ = actions([0, 1, 2, 119, 121], [100, 110, 100, 111, 90])
        self.assertEqual(c["sampledFirst"], 1)
        self.assertEqual(c["orderedFirst"], 0)
        self.assertEqual(c["orderedEqual"], 1)
        self.assertEqual(c["orderedWrongBeforeSaving"], 1)
        self.assertEqual(c["orderedGatedFirst"], 1)

    def test_retry_and_deduplication(self):
        c, _ = actions([0, 1, 70, 150, 185, 241], [100, 90, 91, 110, 95, 90])
        self.assertEqual(c["laterQuote"], 1)
        self.assertEqual(c["signup"], 1)
        self.assertEqual(c["repeated"], 1)
        self.assertEqual(c["orderedLater"], 1)
        self.assertEqual(c["orderedGatedFirst"], 0)
        self.assertEqual(c["orderedGated"], 1)

    @patch.object(lab, "DAY", 480)
    def test_against_direct_poll_enumeration(self):
        for offsets in (
            (1, 59, 60, 70),
            (59, 60, 120, 190),
            (60, 61, 71, 119),
            (5, 70, 191, 420),
        ):
            times = [0, *offsets]
            for changes in product((0, 50, 99, 100, 101), repeat=4):
                values = (100, *changes)
                if any(x == y for x, y in pairwise(values)):
                    continue
                for m, d in product(lab.SAVINGS, lab.DELAYS):
                    self.assertEqual(
                        actions(times, values, m, d),
                        minute_by_minute(times, values, m, d),
                        (times, values, m, d),
                    )

    def test_frozen_archive(self):
        raw = lab.OUT.read_bytes()
        self.assertEqual(lab.digest(raw), lab.PIN)
        data = json.loads(raw)
        lab.validate(data)
        total = data["totals"]["all"]
        self.assertEqual(
            total["counts"],
            {"registrations": 7070168, "stopped": 25764, "equal": 6120, "below": 4288},
        )
        self.assertEqual(
            [total["scores"][f"{m}/10"]["signup"] for m in lab.SAVINGS],
            [992006, 605093, 83973],
        )
        c = total["scores"]["1/10"]
        self.assertEqual(
            [
                c["ordered" + k]
                for k in ("First", "Later", "Equal", "Gated", "GatedFirst")
            ],
            [4253, 158, 6271, 4625, 4440],
        )
        c["signup"] -= 1
        with self.assertRaises(ValueError):
            lab.validate(data)

    def test_reaggregation_cannot_hide_invalid_annual_counts(self):
        for field in (
            "orderedGated",
            "sampledGatedFirst",
            "orderedWrongBeforeSaving",
            "signup",
            "repeated",
        ):
            data = json.loads(lab.OUT.read_bytes())
            data["years"]["2019"]["scores"]["1/10"][field] += 100000
            data["totals"] = lab.combine(data["years"])
            with self.assertRaises(ValueError):
                lab.validate(data)
