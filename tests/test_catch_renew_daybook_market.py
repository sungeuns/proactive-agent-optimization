"""Seller matching, coverage, page boundaries and counterfactual cost checks."""

import unittest
from collections import Counter
from copy import deepcopy
from random import Random
from unittest.mock import patch

from optional import catch_renew_daybook_market as trial


def replay(days):
    data = trial.blank()
    trial.product(data, days)
    return data


def offers(amounts, competitors=0):
    return [
        {0: price, **{seller: 7000 for seller in range(1, competitors + 1)}}
        for price in amounts
    ]


def oracle(days):
    """Read simulated pages row by row and keep real sets of visited seller keys."""
    sources = {label: [] for label in trial.blank()["evidence"]}
    cost = {str(n): Counter() for n in (*trial.DEMAND, "all")}

    def order(row):
        return [k for _, k in sorted((v, k) for k, v in row.items())]

    for index, today in enumerate(days):
        yesterday = days[index - 1] if index else {}
        listed = order(today)
        old = order(yesterday)
        sources["catalog"].append(set(listed))
        sources["prior"].append(set(listed).intersection(old))
        for width in trial.LIMITS:
            first = set(listed[:width])
            sources[f"catalog-{width}"].append(first)
            sources[f"prior-{width}"].append(first.intersection(old))
        for n, row in cost.items():
            wanted = set(old[: int(n)] if n != "all" else old)
            hits = set()
            attempted = rows = 0
            if wanted:
                pages = [listed[j : j + 20] for j in range(0, len(listed), 20)] or [[]]
                for page in pages:
                    attempted += 1
                    rows += len(page)
                    hits.update(wanted.intersection(page))
                    if hits == wanted:
                        break
            row.update(
                asked=len(wanted),
                found=len(hits),
                pages20=attempted,
                rows20=rows,
                moreReads=attempted > len(wanted),
                onePage=attempted == 1,
            )
            if n != "all":
                sources["target-" + n].append(hits)
    stats = {name: Counter() for name in sources}
    entered = 0
    qualified = 0
    for key in set().union(*days):
        first = next(row[key] for row in days if key in row)
        budget = first * 95 // 100
        for i in range(7, len(days)):
            if not all(key in row for row in days[i - 7 : i + 1]):
                continue
            current = days[i][key]
            if not current <= budget < days[i - 1][key]:
                continue
            entered += 1
            dear = {
                j for j in range(i - 7, i) if days[j][key] - current >= first - budget
            }
            if len(dear) < 5:
                continue
            qualified += 1
            for name, seen in sources.items():
                if key not in seen[i - 1]:
                    verdict = "missingYesterday"
                elif len({j for j in dear if key in seen[j]}) >= 5:
                    verdict = "confirmed"
                else:
                    verdict = "tooFew"
                stats[name][verdict] += 1
    return cost, stats, entered, qualified


class Pages(unittest.TestCase):
    def test_end_marker(self):
        self.assertEqual(
            [trial.pages(n, 20) for n in (0, 1, 19, 20, 21, 39, 40, 41)],
            [1, 1, 1, 1, 2, 2, 2, 3],
        )

    def test_empty_day_counts_attempt(self):
        row = replay([{}, {0: 1}, {}, {1: 1}, {}])
        self.assertEqual(row["books"]["prior"]["files"], 2)
        self.assertEqual(row["books"]["prior"]["empty"], 2)
        self.assertEqual(row["demand"]["all"]["found"], 0)
        self.assertEqual(row["demand"]["all"]["pages20"], 2)
        self.assertEqual(row["books"]["catalog"]["files"], 5)
        self.assertEqual(row["books"]["catalog"]["empty"], 3)

    def test_page_stop_or_exhaustion(self):
        today = {k: 100 + k for k in range(61)}
        row = replay([{0: 1, 31: 2, 100: 3}, today])
        self.assertEqual(row["demand"]["1"]["rows20"], 20)
        self.assertEqual(row["demand"]["2"]["pages20"], 2)
        self.assertEqual(row["demand"]["2"]["rows20"], 40)
        self.assertEqual(row["demand"]["3"]["pages20"], 4)
        self.assertEqual(row["demand"]["3"]["rows20"], 61)
        self.assertEqual(row["demand"]["3"]["found"], 2)
        self.assertEqual(row["demand"]["3"]["moreReads"], 1)

    def test_today_price_cannot_pick_target(self):
        row = replay([{0: 100, 1: 90}, {0: 3}])
        self.assertEqual(row["demand"]["1"]["found"], 0)
        self.assertEqual(row["prefix"]["prior-1"]["kept"], 1)

    def test_tie_uses_key(self):
        self.assertEqual(trial.rank({3: 100, 1: 100, 2: 90}), {2: 1, 1: 2, 3: 3})
        self.assertEqual(
            replay([{3: 100, 1: 100}, {1: 110}])["demand"]["1"]["found"], 1
        )

    def test_new_and_returning(self):
        row = replay([{0: 100}, {0: 101, 1: 95}])
        self.assertEqual(row["books"]["prior"]["kept"], 1)
        self.assertEqual(row["books"]["prior"]["rows"], 2)
        self.assertEqual(row["prefix"]["prior-1"]["kept"], 0)
        # The fixed catalog also paid for and retained the first day's listing.
        self.assertEqual(row["prefix"]["catalog-1"]["kept"], 2)

    def test_size_tiers(self):
        for size, group in (
            (1, "1-4"),
            (4, "1-4"),
            (5, "5-9"),
            (10, "10-19"),
            (20, "20-49"),
            (49, "20-49"),
            (50, "50+"),
        ):
            row = replay([{i: i + 1 for i in range(size)}, {}])
            self.assertEqual(row["sizes"][group]["asked"], size)


class Screening(unittest.TestCase):
    def test_first_day_matters(self):
        row = replay(offers([10000, 10000, 10000, 10000, 9200, 9200, 10000, 9500]))
        self.assertEqual(row["qualified"], 1)
        self.assertEqual(row["evidence"]["catalog"]["confirmed"], 1)
        self.assertEqual(row["evidence"]["prior"]["tooFew"], 1)

    def test_same_day_low_is_not_same_seller(self):
        row = replay(offers([10000] * 7 + [9500], competitors=20))
        self.assertEqual(row["evidence"]["catalog-20"]["missingYesterday"], 1)
        self.assertEqual(row["evidence"]["prior-50"]["confirmed"], 1)
        self.assertEqual(row["evidence"]["target-20"]["confirmed"], 0)

    def test_history_needs_complete_truth(self):
        days = offers([10000] * 7 + [9000])
        days[4] = {}
        self.assertEqual(replay(days)["entered"], 0)
        self.assertEqual(replay(days)["qualified"], 0)

    def test_shipping_flags_cannot_merge(self):
        days = [{("seller", True, True): price} for price in [10000] * 7 + [9000]]
        days[1] = {("seller", False, True): 10000}
        self.assertEqual(replay(days)["qualified"], 0)

    def test_not_enough_expensive_days(self):
        row = replay(offers([10000, 10000, 10000, 9999, 9999, 9999, 10000, 9500]))
        self.assertEqual(row["entered"], 1)
        self.assertEqual(row["qualified"], 0)
        self.assertFalse(any(any(s.values()) for s in row["evidence"].values()))

    def test_randomized_explicit_lists(self):
        rng = Random(8012)
        total = 0
        for count in (1, 6, 11, 20, 21, 49, 50, 70):
            days = [
                {
                    k: rng.randrange(9500, 10800)
                    for k in range(count)
                    if rng.random() > 0.035
                }
                for _ in range(21)
            ]
            for i, row in enumerate(days):
                row[0] = 9501 if i in (8, 18) else 10002
            trial_run = replay(days)
            costs, masks, entered, ok = oracle(days)
            total += ok
            self.assertEqual(
                (trial_run["entered"], trial_run["qualified"]), (entered, ok)
            )
            self.assertEqual(costs, trial_run["demand"])
            for name, expected in masks.items():
                self.assertEqual(Counter(trial_run["evidence"][name]), expected, name)
        self.assertGreater(total, 10)


class Aggregate(unittest.TestCase):
    def test_prior_comparison(self):
        rows = list(trial.read()["panels"].values())
        self.assertEqual(sum(r["qualified"] for r in rows), 5550)
        self.assertEqual(sum(r["demand"]["all"]["asked"] for r in rows), 2821375)
        self.assertEqual(sum(r["evidence"]["prior"]["confirmed"] for r in rows), 5524)
        self.assertEqual(sum(r["books"]["prior"]["pages20"] for r in rows), 193858)

    def test_modified_cost(self):
        data = deepcopy(trial.read())
        data["panels"]["1"]["sizes"]["1-4"]["files"] += 1
        with self.assertRaises(ValueError):
            trial.validate(data)

    def test_modified_coverage(self):
        data = trial.read()
        row = data["panels"]["2"]["evidence"]["prior"]
        row["confirmed"] -= 1
        row["tooFew"] += 1
        with self.assertRaises(ValueError):
            trial.validate(data)

    def test_modified_pin(self):
        with patch.object(trial, "PIN", "invalid"), self.assertRaises(ValueError):
            trial.read()
