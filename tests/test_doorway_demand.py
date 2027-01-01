"""Independent tick traces with missed discovery, capped calls and hidden fees."""

import unittest
from random import Random
from unittest.mock import patch

from optional import doorway_demand as m


def view(day, stamp, item, owner=1):
    return (
        f"2020-01-{day:02} {stamp} UTC",
        "view",
        str(item),
        "",
        "",
        "",
        "20.00",
        str(owner),
        "",
    )


class Doorway(unittest.TestCase):
    def test_months_bands_and_paired_results(self):
        data = m.load()
        result = m.totals(data)
        base = result["base"]
        self.assertEqual(
            (base["buyers"], base["pairs"], base["first"], base["opening"]),
            (4774, 8697, 1300, 3),
        )
        self.assertEqual(
            (base["store_buyers"], base["store_pairs"], base["store_first"]), (8, 21, 4)
        )
        for k, expected in {
            "one": (695, 917, 916, 914),
            "two": (791, 913, 912, 910),
            "open": (695, 1233, 1241, 1230),
            "two_open": (854, 1283, 1278, 1282),
        }.items():
            rows = result[k]
            self.assertEqual(
                tuple(
                    rows[mode]["exact"]
                    for mode in ("single", "learn", "stable", "document")
                ),
                expected,
            )
            self.assertEqual(rows["native"], rows["stable"])
            self.assertEqual(
                sum(m.totals(data, b)[k]["stable"]["exact"] for b in m.BANDS),
                rows["stable"]["exact"],
            )
        self.assertEqual(
            result["one"]["stable"],
            {
                "exact": 916,
                "eventual": 1239,
                "reads": 309268,
                "docs": 0,
                "carts": 7766,
                "gain": 263,
                "loss": 42,
                "learn_gain": 15,
                "learn_loss": 16,
                "lag": 1392,
            },
        )
        data["months"]["2019-Nov"]["one"]["one"]["stable"]["loss"] += 1
        with self.assertRaises(ValueError):
            m.check(data)

    def test_equal_coverage_different_read_counts(self):
        row = m.tally([([(1, 1900), (2, 1900)], True, False)], [{}, {}], set())[
            "two_to_four"
        ]["two"]
        self.assertEqual(row["single"]["reads"], 4)
        self.assertEqual(row["native"]["reads"], 2)
        self.assertEqual(row["learn"]["reads"], 3)
        self.assertEqual(row["defer"], row["single"])
        self.assertEqual(row["document"]["reads"], 2)
        self.assertEqual(row["document"]["docs"], 1)

    def test_no_cache_collision(self):
        random = Random(14)
        for n in (1, 2, 3, 16, 17, 35):
            slots = [
                {i: random.choice((0, 1400, 1800, 2200)) for i in range(n)}
                for _ in range(68)
            ]
            group = [(i, 1900) for i in range(n)]
            result = m.tally([(group, False, False)], slots, set())
            table = next(iter(result.values()))
            inventory = m.catalog(slots, range(n), set())
            for key, (gets, quota) in m.LIMITS.items():
                for method, (start, document) in m.routes(
                    n, False, False, gets
                ).items():
                    visits, reads, docs, carts = m.walk(
                        list(inventory.values()),
                        [1900] * n,
                        gets,
                        quota,
                        start,
                        document,
                    )
                    row = table[key][method]
                    self.assertEqual(
                        (n - visits.count(None), reads, docs, carts),
                        (row["eventual"], row["reads"], row["docs"], row["carts"]),
                    )

    def test_half_hour_and_no_post_enrollment_leakage(self):
        day10 = [
            view(10, "23:29:59", 1),
            view(10, "23:30:00", 3, 2),
            view(10, "23:59:59", 1, 3),
        ]
        prior = [view(day, "01:00:00", 1, o) for o in range(1, 4) for day in (1, 2)]
        after = [view(11, "00:00:00", 1)]
        with patch.object(m.stow.source.lead.pool, "assignment", return_value=(1, 0)):
            groups, _ = m.read(prior + day10 + after)
        self.assertEqual(
            [(store, target) for _, store, target in groups],
            [(False, False), (True, False), (True, True)],
        )

    def test_repeated_and_simultaneous_discounts(self):
        price = (1500, 1850, (0, True), 1850)
        paths = [[price] * 3, [price] * 3, [price] * 3]
        caps = [1900] * 3
        self.assertEqual(m.walk(paths, caps, 1, 1, 0, False), ([0, 1, 2], 3, 0, 3))
        self.assertEqual(m.walk(paths, caps, 1, None, 0, False), ([0, 0, 0], 1, 0, 3))
        self.assertEqual(m.walk(paths, caps, 1, None, 1, False), ([0, 1, 1], 2, 0, 3))
        self.assertEqual(m.walk(paths, caps, 1, None, 0, True), ([1, 1, 1], 1, 1, 3))
        self.assertEqual(m.walk(paths, caps, 2, None, 0, True), ([0, 0, 0], 1, 1, 3))
        self.assertEqual(
            m.walk(paths, caps, 1, None, None, False), ([0, 1, 2], 3, 0, 3)
        )

    def test_gaps_private_failure_and_recovery(self):
        fail = (1700, 1700, (1, True), 1950)
        lower = (1600, 1600, (1, True), 1850)
        paths = [[None, fail, fail, None, lower], [None] * 5]
        self.assertEqual(
            m.walk(paths, [1900, 1900], 1, 1, 0, False), ([4, None], 5, 0, 2)
        )
        self.assertEqual(m.paired([0, 2, None], [1, 1, None], [0, 1, None]), (1, 1))

    def test_missed_discovery_retains_watch(self):
        groups = [
            ([(1, 1900), (2, 1900)], False, False),
            ([(1, 1900), (2, 1900)], True, False),
        ]
        group = m.tally(groups, [{1: 1500, 2: 1500}] * 2, set())["two_to_four"]
        self.assertEqual(group["base"]["first"], 4)
        self.assertEqual(group["open"]["store30"]["exact"], 3)
        self.assertEqual(group["open"]["target30"]["exact"], 2)
        self.assertEqual(group["open"]["stable"], group["open"]["native"])
        self.assertEqual(group["open"]["store30_learn"]["eventual"], 4)


if __name__ == "__main__":
    unittest.main()
