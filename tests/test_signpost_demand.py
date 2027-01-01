"""Discovery boundaries, re-enrollment isolation and independently checked billing."""

import unittest
from unittest.mock import patch

from optional import signpost_demand as m


def event(day, item, category, owner=1, kind="view", price="20.00", hour=0):
    return (
        f"2020-01-{day:02} {hour:02}:00:00 UTC",
        kind,
        str(item),
        str(category),
        "",
        "",
        price,
        str(owner),
        "",
    )


def observe(records):
    with patch.object(
        m.stow.source.lead.pool, "assignment", side_effect=lambda _, owner: (owner, 0)
    ):
        return m.observations(records)


class Placement(unittest.TestCase):
    def test_aggregate_profiles_billing_and_monotonicity(self):
        raw = m.load()
        total = m.totals(raw)
        expected = {
            "item": (1041, 1736, 271, 261),
            "category": (1064, 2217, 331, 317),
            "store": (1206, 3306, 512, 494),
            "shared_item": (1041, 2920, 444, 426),
            "shared_category": (1064, 2971, 450, 432),
        }
        for key, counts in expected.items():
            table = total[key]
            self.assertEqual(
                tuple(table["10"][k] for k in ("buyers", "pairs", "first", "second")),
                counts,
            )
            for day in m.DAYS:
                for calls in (1, 3):
                    fees = m.costs(table[day], calls)
                    for name, value in fees.items():
                        self.assertEqual(
                            value,
                            sum(
                                m.costs(r[key][day], calls)[name]
                                for r in raw["months"].values()
                            ),
                        )
            self.assertEqual(table["1"], table["2"])
        row = total["store"]["10"]
        self.assertEqual(
            m.costs(row), {"sieve": 6381, "poll": 85013, "rank": 8204, "extra": 1206}
        )
        self.assertEqual(m.costs(row, known=True)["rank"], 5584)
        self.assertEqual(m.costs(row, separate=True)["sieve"], 9687)
        self.assertEqual(m.costs(total["item"]["1"], 3)["sieve"], 33608)
        raw["months"]["2019-Nov"]["shared_category"]["10"]["buyers"] += 1
        with self.assertRaises(ValueError):
            m.check(raw)

    def test_latest_eligible_page_and_no_leakage(self):
        records = [
            event(1, 1, 11),
            event(3, 1, 11),
            event(2, 2, 22),
            event(8, 2, 22),
            event(6, 3, 11),
            event(9, 4, 33),
            event(10, 5, 11, kind="purchase"),
            event(10, 1, 11, kind="cart"),
            event(10, 9, 22, owner=10),
            event(11, 1, 11, price="15.00"),
            event(11, 1, 11, price="15.00", hour=6),
            event(11, 2, 22, price="15.00", hour=12),
            event(27, 9, 11),
            event(28, 2, 22, price="9.99"),
        ]
        groups, daily, slots = observe(records)
        self.assertEqual(groups, [[(1, 1900, (3, 6, 9)), (2, 1900, (8, 8, 9))]])
        self.assertEqual(slots[-1], {})
        self.assertEqual(
            {i: d for i, _, d in observe(records[::-1])[0][0]},
            {1: (3, 6, 9), 2: (8, 8, 9)},
        )
        result = m.tally(groups, daily, slots, set())
        self.assertEqual(result["shared_item"]["8"]["first"], 2)
        self.assertEqual(result["shared_item"]["8"]["second"], 1)
        self.assertEqual(result["shared_category"]["8"]["partial"], 0)
        self.assertEqual(result["shared_item"]["9"]["pairs"], 0)
        for day in range(1, 11):
            for scope, dates in {
                "item": (3, 8),
                "category": (6, 8),
                "store": (9, 9),
            }.items():
                row = result[scope][str(day)]
                active = sum(date >= day for date in dates)
                self.assertEqual(row["first"], active)
                self.assertEqual(row["second"], int(day <= dates[0]))
                self.assertEqual(row["partial"], int(active == 1))
                self.assertEqual(row["buyers"], int(active > 0))
                self.assertEqual(row["pairs"], active)
                self.assertEqual(row["seller"], active)

    def test_category_unknown_conflict_and_cross_owner(self):
        records = [
            event(1, 1, ""),
            event(2, 1, 9),
            event(1, 2, 8),
            event(3, 2, 9),
            event(4, 2, 9),
            event(8, 3, 9),
            event(5, 4, 3),
            event(6, 4, 3),
            event(10, 5, 3, owner=2),
            event(1, 6, 9),
            event(2, 6, 9),
            event(7, 6, 9, kind="purchase"),
            event(8, 7, 9),
            event(8, 7, 9, hour=12),
            event(1, 8, 9, owner=10),
            event(10, 8, 9, owner=10),
        ]
        groups, _, _ = observe(records)
        self.assertEqual(
            groups, [[(1, 1900, (2, 2, 8)), (2, 1900, (4, 4, 8)), (4, 1900, (6, 6, 8))]]
        )

    def test_refresh_is_per_reached_buyer(self):
        data = [[(1, 1900, (5, 8, 10)), (2, 1900, (6, 9, 10))], [(1, 1900, (6, 6, 6))]]
        partial_rows, partial = m.selected(data, 0, 6)
        self.assertEqual(partial_rows, [[(2, 1900)], [(1, 1900)]])
        self.assertEqual(partial, 1)
        result = m.tally(data, [{1: 2000, 2: 2000}], [{1: 1500, 2: 1500}] * 2, set())
        all_items = result["item"]["5"]
        self.assertEqual(all_items["seller"], 2)
        self.assertEqual(all_items["register"], 2)
        self.assertEqual(all_items["sieve"], 4)
        self.assertEqual(m.costs(all_items)["sieve"], 2 + 3 + 2 + 4 + 2)
        self.assertEqual(m.costs(all_items, separate=True)["extra"], 5)
        self.assertEqual(m.costs(all_items, 3, profile=False)["sieve"], 2 + 3 * 5 + 4)
        with self.assertRaises(ValueError):
            m.costs(all_items, True)
        with self.assertRaises(ValueError):
            m.selected(data, 2, 11)


if __name__ == "__main__":
    unittest.main()
