"""Rebuild change and rank notifications independently using explicit prefixes."""

import random
import unittest

from optional import booth_demand as m


def offers(path, waiver):
    # Each tuple retains time, unit, revision, minimum possible amount and actual amount.
    rows = []
    for t, unit in enumerate(path):
        if unit:
            promo = 28 <= t < 56
            required = 0 if promo else 100
            delivery = 250 if unit < 2000 else 0
            group = (1 if promo else 0 if t < 28 else 2, delivery)
            low = unit + required + (0 if promo else delivery)
            value = unit + required + (0 if waiver and promo else delivery)
            rows.append((t, unit, group, low, value))
    return rows


def reference(rows, public):
    wanted = {k: set() for k in ("price", "delta", "pair", "rank", "sieve")}
    charged = set()
    for i, (t, unit, g, low, value) in enumerate(rows):
        prior = rows[:i]
        if not prior or unit != prior[-1][1]:
            wanted["price"].add(t)
        if not prior or (unit, g) != prior[-1][1:3]:
            wanted["delta"].add(t)
        within = [v for _, v, key, _, _ in prior if key == g]
        if within.count(unit) < 2:
            wanted["pair"].add(t)
        if low <= public and len([v for v in within if v <= unit]) < 2:
            wanted["rank"].add(t)
        if value <= public and sum(other[-1] <= value for other in prior) < 2:
            wanted["sieve"].add(t)
        if (
            low <= public
            and sum(other[-1] <= low for other in prior) < 2
            and g not in {r[2] for r in prior if r[0] in charged}
        ):
            charged.add(t)
    return wanted, charged


class Booth(unittest.TestCase):
    def test_archive_and_symmetric_prices(self):
        captured = m.load()
        row = m.totals(captured)
        self.assertEqual(
            (
                row["price_miss_first"],
                row["delta_miss_first"],
                row["delta_miss_second"],
                row["delta_lost_retry"],
            ),
            (416, 0, 1244, 1123),
        )
        self.assertEqual(
            m.costs(row),
            {
                "poll": 325112,
                "delta": 32997,
                "pair": 50053,
                "rank": 25458,
                "sieve": 14388,
                "hybrid": 21102,
            },
        )
        self.assertEqual(
            m.costs(row, 3),
            {
                "poll": 341384,
                "delta": 49269,
                "pair": 66325,
                "rank": 41730,
                "sieve": 28834,
                "hybrid": 34712,
            },
        )
        self.assertEqual(m.costs(row, 3, known=True)["rank"], 21222)
        self.assertEqual(m.costs(row, 1, trial="retry")["sieve"], 15639)
        self.assertEqual(m.costs(row, 1, stop=True)["sieve"], 13254)
        self.assertEqual(
            m.costs(row, 1, extra=18123)["sieve"], m.costs(row)["poll"] // 10
        )
        for key in m.EXACT:
            self.assertEqual(
                sum(m.costs(r)[key] for r in captured["months"].values()),
                m.costs(row)[key],
            )
        captured["months"]["2019-Dec"]["delta_miss_first"] += 1
        with self.assertRaises(ValueError):
            m.check(captured)

    def test_reference_paths_and_buyer_learning(self):
        rng = random.Random(213)
        for _ in range(180):
            path = rng.choices((0, None, 900, 1000, 1400, 1800, 1999, 2000, 2001), k=68)
            rows = offers(path, rng.choice([True, False]))
            truth = {t: v for t, *_, v in rows}
            public = rng.randrange(900, 2300)
            expected, quotes = reference(rows, public)
            approved = {t: truth[t] for t in quotes}
            sends, carts = m.signals(path, public, approved.__getitem__)
            self.assertEqual(carts, len(quotes))
            self.assertEqual(sends, expected)
            for cap in (public, public - 133):
                goals = [t for t, v in truth.items() if v <= cap][:2]
                paid = []
                for j in range(2):
                    end = goals[j] if len(goals) > j else len(path)
                    initial = {}
                    for t, _, key, low, value in rows:
                        if t <= end and low <= cap:
                            initial.setdefault(key, value)
                    paid.append(sum(v > cap for v in initial.values()))
                for method in ("pair", "rank"):
                    hits, learn = m.local(path, sends[method], cap, truth.__getitem__)
                    self.assertEqual(hits, goals)
                    self.assertEqual(list(learn), paid)

    def test_version_and_duplicate_opportunities(self):
        # Price never changes. Only the fee drops at the week boundary.
        data = m.tally(
            [[(1, 1100)]], [{1: 1300}], [{1: 1000}] + [{}] * 27 + [{1: 1000}] * 3, {1}
        )
        self.assertEqual(data["price_miss_first"], 1)
        self.assertEqual(data["delta_miss_first"], 0)
        self.assertEqual(data["delta_miss_second"], 1)
        self.assertEqual(data["delta_lost_retry"], 1)
        self.assertEqual(data["posts_pair"], 3)
        self.assertEqual(data["posts_rank"], 3)
        self.assertEqual(data["posts_sieve"], 3)
        self.assertEqual(data["first"], 1)
        self.assertEqual(data["second"], 1)
        self.assertNotIn("delta", m.costs(data, trial="retry"))

    def test_buyers_ticks_and_charges(self):
        # One crowded basket, one repeated SKU and a conflicting observation in the gap.
        daily = [dict.fromkeys(range(18), 2000)]
        ticks = [
            dict.fromkeys(range(18), 1100),
            {0: 0},
            dict.fromkeys(range(18), 1100),
            dict.fromkeys(range(18), 1050),
        ]
        cohorts = [[(i, 1500) for i in range(18)], [(0, 1460)]]
        row = m.tally(cohorts, daily, ticks, set())
        self.assertEqual(row["register"], 3)
        self.assertEqual(row["multi"], 1)
        self.assertEqual(row["seller"], 18)
        self.assertEqual(row["central"], 1)
        self.assertEqual(row["normal_sieve"], 3)
        self.assertEqual(row["retry_sieve"], 6)
        self.assertEqual(row["sieve"], 9)
        self.assertEqual(row["delta_miss_second"], 19)
        self.assertEqual(row["delta_lost_retry"], 0)
        self.assertEqual(m.costs(row, 1, stop=True)["sieve"], 3 + 19 + 18 + 3)
        self.assertEqual(
            m.costs(row, 3, trial="retry", stop=True)["sieve"], 3 + 3 * (38 + 18) + 6
        )
        self.assertEqual(m.costs(row, 1, extra=99)["sieve"], 3 + 19 + 18 + 9 + 99)
        with self.assertRaises(ValueError):
            m.costs(row, True)
        with self.assertRaises(ValueError):
            m.costs(row, extra=-1)

    def test_previously_unseen_version_costs(self):
        # One failed quote in the waiver week for a buyer with a low private budget.
        ticks = [{1: 1000}] * 28 + [{1: 1000}] * 28 + [{}]
        data = m.tally([[(1, 1010)]], [{1: 1200}], ticks, set())
        self.assertEqual(data["normal_learn"], 1)
        self.assertEqual(data["normal_private"], 1)
        known = m.costs(data, 3, known=True)
        learned = m.costs(data, 3)
        self.assertEqual(learned["sieve"], known["sieve"])
        for method in ("delta", "poll", "pair", "rank", "hybrid"):
            self.assertEqual(learned[method] - known[method], 3)


if __name__ == "__main__":
    unittest.main()
