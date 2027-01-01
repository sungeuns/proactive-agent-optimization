"""Audit packing costs from actual request partitions and a small independent price walk."""

import copy
import unittest
from collections import Counter
from random import Random
from unittest.mock import patch

from optional import stow_demand as m


def greedy(cohorts, daily, slots, free):
    """Walk one tick at a time and form real, identity-separated chunks."""
    raw = {name: Counter() for name in ("reads", "five", "drop", "register")}
    check = Counter()
    for person, watch in enumerate(cohorts):
        raw["register"][person, 0] = len(watch)
        for product, limit in watch:
            history = []
            failures = set()
            eligible = []
            sent = {"drop": [], "five": []}
            high = max(
                day[product] + (250 if day[product] < 2000 else 0)
                for day in daily
                if day.get(product)
            )
            for t, frame in enumerate(slots):
                if not eligible:
                    raw["reads"][person, t] += 1
                base = frame.get(product)
                if not base:
                    continue
                waived = 28 <= t < 56
                freight = 250 if base < 2000 else 0
                fee = freight if not (waived and product in free) else 0
                total = base + fee + (0 if waived else 100)
                if len([v for v in history if v <= total]) < 2:
                    for key, allowed in (
                        ("drop", total < high),
                        ("five", 100 * total <= 95 * high),
                    ):
                        if allowed:
                            raw[key][person, t] += 1
                            sent[key].append(t)
                history.append(total)
                if total <= limit:
                    eligible.append(t)
                elif not eligible and base + (0 if waived else freight) <= limit:
                    failures.add((t // 28, base < 2000))
            check["learn"] += len(failures)
            check["first"] += bool(eligible)
            check["second"] += len(eligible) >= 2
            for hits in sent.values():
                if [i for i in hits if i in eligible][:2] != eligible[:2]:
                    raise AssertionError("first two timings")
    for kind, groups in raw.items():
        for width in m.WIDTHS:
            check[kind + "_" + str(width)] = sum(
                len(range(0, n, width or n)) for n in groups.values()
            )
    return check


class Batches(unittest.TestCase):
    def test_eligibility_does_not_coalesce_shoppers(self):
        daily = [{1: 2001, 2: 1999, 3: 2100, 4: 0} for _ in range(10)]
        daily[9] = {1: 2650, 2: 2210, 3: 1800, 4: 0}
        users = {1: {1: 3, 2: 7, 3: 3, 4: 3}, 2: {1: 7, 3: 1027, 2: 1}, 3: {1: 3}}
        with patch.object(
            m.source.lead.pool,
            "assignment",
            side_effect=lambda _, u: (10 if u == 3 else 9, 0),
        ):
            self.assertEqual(
                m.enroll(users, daily), [[(1, 1900), (2, 2136), (3, 1995)], [(1, 1900)]]
            )
        daily[9][3] = 1600
        with patch.object(m.source.lead.pool, "assignment", return_value=(0, 0)):
            self.assertNotIn((3, 1995), m.enroll(users, daily)[0])

    def test_independent_price_walk_and_physical_chunking(self):
        rng = Random(149)
        for n in (1, 4, 5, 17, 36):
            daily = [{i: 2100 for i in range(n)}, {i: 1999 for i in range(n)}]
            slots = [
                {
                    i: rng.choice([None, 0, 1800, 2001, 2010, 2200, 1950])
                    for i in range(n)
                }
                for _ in range(68)
            ]
            for i in range(n):
                slots[60][i] = slots[61][i] = 1500
            free = set(range(0, n, 2))
            cohorts = [
                [(i, 2136) for i in range(n)],
                [(i, 1995) for i in range(n // 2, n)],
                [(n - 1, 1995)],
            ]
            got = m.tally(cohorts, daily, slots, free)
            for key, count in greedy(cohorts, daily, slots, free).items():
                self.assertEqual(got[key], count, (n, key))
            self.assertEqual(got["first"], got["pairs"])
            self.assertEqual(got["second"], got["pairs"])
            self.assertEqual(got["register_0"], 3)

    def test_reception_and_registered_items_keep_distinct_rights(self):
        watches = [[(1, 2090), (2, 2090)], [(2, 2090)]]
        daily = [{1: 2200, 2: 2200}]
        data = m.tally(
            watches,
            daily,
            [{1: 1950, 2: 1900}, {1: 1500, 2: 1500}, {1: 1500, 2: 1500}],
            set(),
        )
        self.assertEqual(
            [
                data[k]
                for k in ("reads_1", "reads_0", "five_1", "five_0", "first", "second")
            ],
            [6, 4, 6, 4, 3, 3],
        )
        data["seller"] = 1
        bills = m.costs(data, 0, "batch")
        self.assertEqual(bills["five"], 2 + 4 + 3 * (3 + 1))
        self.assertEqual(bills["batched"], 2 + 4 + 3 * 3)
        self.assertEqual(bills["poll"], 2 + 6 + 3 * 3)
        self.assertEqual(m.costs(data, 0, "local")["five"], bills["five"] - 2)

    def test_sums_match_prior_measurements_and_comparators(self):
        data = m.load()
        row = m.totals(data)
        self.assertEqual(
            [
                row[k]
                for k in (
                    "buyers",
                    "single",
                    "pairs",
                    "first",
                    "second",
                    "learn",
                    "seller",
                )
            ],
            [4774, 3672, 8697, 1300, 1251, 6869, 48],
        )
        for suffix, values in [
            ("register", [8697, 5346, 4823, 4774]),
            ("reads", [554170, 344575, 312153, 309225]),
            ("drop", [4503, 3462, 3350, 3344]),
            ("five", [2878, 2393, 2342, 2341]),
        ]:
            self.assertEqual(
                [row[suffix + "_" + str(w)] for w in (1, 4, 16, 0)], values
            )
        self.assertEqual(
            m.costs(row, 16, "batch"),
            {
                "registration": 4823,
                "poll": 583500,
                "batched": 341483,
                "drop": 12217,
                "five": 11209,
            },
        )
        self.assertEqual(m.costs(row, 1, "one")["five"], 15619)
        for width in m.WIDTHS:
            for mode in ("one", "local", "cart", "batch"):
                bill = m.costs(row, width, mode)
                self.assertGreater(bill["five"] * 100, 604768)
                self.assertGreaterEqual(bill["drop"], bill["five"])
                self.assertGreaterEqual(bill["poll"], bill["batched"])
                self.assertEqual(
                    sum(
                        m.costs(c, width, mode)["batched"]
                        for c in data["months"].values()
                    ),
                    bill["batched"],
                )

    def test_reject_tampering_unknown_plans_and_impossible_widths(self):
        data = m.load()
        for key, value in [
            ("buy", 0),
            ("buyers", False),
            ("register_4", 0),
            ("drop_1", 0),
            ("second", False),
            ("learn", 1),
        ]:
            bad = copy.deepcopy(data)
            next(iter(bad["months"].values()))[key] = value
            with self.assertRaises(ValueError):
                m.check(bad)
        for width in (True, -1, 2, 8, None):
            with self.assertRaises(ValueError):
                m.pack(5, width)
        with self.assertRaises(ValueError):
            m.costs(m.totals(data), 16, "invalid")

    def test_unseen_watch_cannot_disappear_from_polling(self):
        result = m.tally(
            [[(1, 1900)], [(1, 1900)]], [{1: 2000}], [{} for _ in range(68)], set()
        )
        self.assertEqual(
            (result["reads_1"], result["reads_0"], result["drop_1"], result["first"]),
            (136, 136, 0, 0),
        )
        with self.assertRaises(ValueError):
            m.tally([[(1, 1900), (1, 1900)]], [{1: 2000}], [{}], set())
