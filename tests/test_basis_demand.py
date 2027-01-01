import copy
import itertools
import unittest
from collections import Counter

from optional import basis_demand as d


class BasisDemand(unittest.TestCase):
    def test_physical_rounds_and_exclusive_epoch_ends(self):
        # Two different items in one price bucket, a different price and a special contract.
        masks = {}
        for sku, low, times in (
            (1, True, [0, 27, 28, 55, 56, 67]),
            (9, True, [27, 55, 67]),
            (1, False, [1, 30, 60]),
            (17, True, [27, 55, 67]),
        ):
            for tick in times:
                d.add_mask(masks, (sku, low), tick)
                d.add_mask(masks, (sku, low), tick)
        paid = d.costs(masks, {17})
        self.assertEqual(paid["8"], [12, 9])
        self.assertEqual(paid["64"], [15, 12])
        self.assertEqual(paid["item"], [15, 12])
        self.assertEqual(d.costs(masks, set())["1"], [9, 6])

    def test_first_affordable_round_and_same_surcharge_memory(self):
        # Independent enumeration across the 20.00 price boundary and a tariff transition.
        for values in itertools.product((0, 1750, 1900, 1999, 2000, 2001), repeat=3):
            slots = [{} for _ in range(30)]
            for t, value in enumerate(values, start=27):
                slots[t] = {8: value}
            for free in (set(), {8}):
                limits = [1750, 1900, 1999, 2000, 2100]
                rows = [(1, 0, 8, cap) for cap in limits]
                measured = d.notices(rows, slots, free, 1)
                direct = d.simulate(rows, slots, free, True, 1)["counts"]
                hits = known = charged = 0
                for cap in limits:
                    paid = set()
                    for t, p in enumerate(values, start=27):
                        if not p:
                            continue
                        known += 1
                        fee = 0 if p >= 2000 or (8 in free and t >= 28) else 250
                        if p + fee + (100 if t == 27 else 0) <= cap:
                            hits += 1
                            break
                        if p + (250 if p < 2000 and t == 27 else 0) <= cap:
                            paid.add((t == 27, p >= 2000))
                    charged += len(paid)
                self.assertEqual(
                    (measured["hits"], measured["positive"], measured["rejected"]),
                    (hits, known, charged),
                )
                self.assertEqual((direct["hits"], direct["learn"]), (hits, charged))

    def test_missing_prices_and_causal_records(self):
        slots = [{2: 1000}, {}, {2: 900}] + [{} for _ in range(25)] + [{2: 900}]
        for k in (0, 1, 2, 3, 27, 28, 29):
            whole = d.announcements(slots, 2, True, 0, 1)
            prefix = d.announcements(slots[:k], 2, True, 0, 1)
            self.assertEqual([x for x in whole if x[0] < k], prefix)
        result = d.notices([(0, 0, 2, 900)], slots, {2}, 1)
        self.assertEqual(result["unit_miss"], 1)
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["positive"], 3)
        self.assertEqual(result["hits"], 1)

    def test_exact_integral_request_limits(self):
        x = Counter(reads=51, pairs=5, hits=3)
        for factor, probes, extra in itertools.product([10, 100], [0, 8, 15], [0, 13]):
            n = d.threshold(x, factor, probes, extra)
            y = factor * (51 + 3 * (8 + probes) + extra)
            self.assertLess(d.requests(x, n - 1), y)
            self.assertGreaterEqual(d.requests(x, n), y)
            m = d.threshold(x, factor, probes, carts_only=True)
            self.assertEqual(m + 3, factor * (3 + probes))

    def test_replay_contract_and_cross_check(self):
        data = d.load()
        c, v = d.aggregate(data, "waiver", "ten")
        self.assertEqual((c["pairs"], c["hits"], c["learn"]), (8697, 1133, 6042))
        self.assertEqual(
            (v["full", "item", 0], v["full", "1", 0], v["full", "1", 1]),
            (1840599, 1088, 48),
        )
        self.assertEqual(
            (d.requests(c, c["learn"]), d.requests(c, 48)), (188313, 170331)
        )
        for case in ("waiver", "delivery"):
            edited = copy.deepcopy(data)
            del edited[d.MONTHS[-1]][case]["ten"]
            with self.assertRaises(ValueError):
                d.check(edited)

    def test_unit_minimum_can_arrive_late_without_missing_all_later_alerts(self):
        # Cheapest unit was already seen before fees fell. A later lower price eventually arrives.
        slots = [{3: 1000}] + [{}] * 27 + [{3: 1000}, {3: 999}]
        row = d.notices([(7, 0, 3, 1000)], slots, {3}, 1)
        self.assertEqual(
            (row["unit_hit"], row["unit_late"], row["unit_miss"]), (0, 1, 0)
        )
        self.assertEqual((row["positive"], row["total"], row["unit"]), (2, 2, 2))
        self.assertEqual((row["subgroups"], row["hits"]), (2, 1))

    def test_cost_per_first_opportunity_survives_strong_baseline(self):
        data = d.load()
        for mode, direct, events, grouped, tariff, wins in (
            ("ten", 188313, 69764, 46221, 46077, 0),
            ("often", 604768, 75986, 48733, 48589, 3),
        ):
            totals = Counter()
            above = 0
            for month, values in data.items():
                w = values["waiver"][mode]["counts"]
                n = values["delivery"][mode]
                common = 3 * (w["pairs"] + w["hits"])
                individual = 3 * n["rejected"]
                probes = 3 * values["waiver"]["full"]["1"][1]
                totals["direct"] += common + w["reads"] + individual
                totals["events"] += common + n["subgroups"] + individual
                totals["grouped"] += common + n["total"] + probes
                totals["tariff"] += common + n["total"]
                above += common + w["reads"] + individual >= 10 * (
                    common + n["total"] + probes
                )
                self.assertEqual(n["hits"], w["hits"], month)
            self.assertEqual(tuple(totals.values()), (direct, events, grouped, tariff))
            self.assertEqual(above, wins)
            summary = d.compare(data, mode)
            self.assertEqual(
                (
                    summary["poll"],
                    summary["records"],
                    summary["grouped_records"],
                    summary["tariff_records"],
                ),
                tuple(totals.values()),
            )
            self.assertLess(events, 2 * grouped)
