"""Reconstruct all observation schedules directly from minute prices."""

from collections import Counter
from copy import deepcopy
from itertools import product
from unittest import TestCase

from optional import catch_cross_poll as p

DAY = 24 * 60


def histories():
    # Include an older sample, one right at the boundary, an interior jump,
    # two adjacent minutes, and an edit after the return.
    stamps = [
        0,
        DAY - 400,
        DAY - 240,
        DAY - 181,
        DAY - 180,
        DAY - 179,
        DAY - 42,
        DAY - 2,
        DAY,
        DAY + 5,
    ]
    for path in product((960, 1040), repeat=8):
        prices = [1000, *path, 1100]
        yield [
            (t, amount)
            for i, (t, amount) in enumerate(zip(stamps, prices, strict=True))
            if i == 0 or prices[i - 1] != amount
        ]


def sampled(prices, cap, every):
    prev = prices[0]
    start = None
    witness = False
    for t in range(every, DAY + 1, every):
        if prices[t] > cap:
            start = None
            if t >= DAY - 180:
                witness = True
        elif prev > cap:
            start = t
        prev = prices[t]
    return prices[DAY] <= cap and witness, start is not None and start > DAY - 180


class TestCrossPoll(TestCase):
    def test_literal_reads_and_costs(self):
        schedules = {
            f"edge{n}": list(range(DAY - 180, DAY, 180 // n)) for n in p.FOCUSED
        }
        schedules["selected"] = [DAY - 180, DAY - 42]
        for rows in histories():
            prices = [0] * (DAY + 1)
            for t, value in rows:
                if t <= DAY:
                    prices[t:] = [value] * (DAY + 1 - t)
            for cut in p.CUTS:
                cap = prices[0] - cut
                key = p.observations(rows, DAY, cut)
                results = p.evaluate(Counter({key: 1}), 138)
                entry = next(
                    (i for i in range(DAY, 0, -1) if prices[i] <= cap < prices[i - 1]),
                    None,
                )
                truth = prices[DAY] <= cap and entry is not None and entry > DAY - 180
                self.assertEqual(results["eligible"], int(truth))
                arms = results["outcomes"]
                for n in p.DAILY:
                    certain, optimistic = sampled(prices, cap, DAY // n)
                    for method, vote in (("day", certain), ("seen", optimistic)):
                        item = arms[method + str(n)]
                        self.assertEqual(item["tp"], int(truth and vote))
                        self.assertEqual(item["fp"], int(not truth and vote))
                        self.assertEqual(item["total"], n)
                for name, times in schedules.items():
                    found = False
                    calls = 1
                    for t in times:
                        calls += 1
                        if prices[t] > cap:
                            found = True
                            break
                    item = arms[name]
                    self.assertEqual(item["total"], calls)
                    self.assertEqual(item["tp"], int(found and prices[DAY] <= cap))
                    self.assertEqual(item["fp"], 0)

    def test_missing_witness_and_expired_entry(self):
        # The same probes hide either a decline just before the window or one just inside it.
        records = [
            p.observations([(0, 1000), (DAY - age, 960)], DAY, 20) for age in (179, 180)
        ]
        r = p.evaluate(Counter(records))["outcomes"]
        self.assertEqual([r["high"]["tp"], r["high"]["fp"]], [1, 0])
        self.assertEqual([r["seen12"]["tp"], r["seen12"]["fp"]], [1, 1])
        self.assertEqual([r["day8"]["tp"], r["day8"]["fp"]], [1, 0])

    def test_pair_disagrees_in_both_directions(self):
        stale = [(0, 1000), (DAY - 300, 970), (DAY - 120, 960), (DAY - 20, 950)]
        hidden = [(0, 1000), (DAY - 10, 1050), (DAY - 9, 990), (DAY - 8, 980)]
        for rows, cut, error in [(stale, 20, "fp"), (hidden, 0, "miss")]:
            table = Counter({p.observations(rows, DAY, cut): 1})
            arms = p.evaluate(table)["outcomes"]
            self.assertEqual(arms["pair"][error], 1)
            self.assertEqual(arms["high"][error], 0)

    def test_earliest_tie_and_already_captured(self):
        training = Counter(
            {
                ((1 << 3) | (1 << 12), True, False, ()): 2,
                ((1 << 5) | 1, True, False, ()): 30,
                (1 << 6, False, False, ()): 100,
            }
        )
        self.assertEqual(p.learned(training), 3)

    def test_integrity_checks(self):
        saved = p.read()
        for key in ("miss", "fp", "tp", "reads", "total", "fp_method_only"):
            duplicate = deepcopy(saved)
            duplicate["grids"]["20"]["all"]["outcomes"]["high"][key] += 1
            with self.assertRaises(ValueError):
                p.audit(duplicate)
        duplicate = deepcopy(saved)
        duplicate["sources"]["plan"] = ""
        with self.assertRaises(ValueError):
            p.audit(duplicate)
