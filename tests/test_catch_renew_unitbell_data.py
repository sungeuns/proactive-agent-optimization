"""Quantity history checks with tiny schedules and the companion CSV logic."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import pairwise, product

from optional import catch_renew_unitbell_data as d
from tools import offerwatch_renew_unitbell_compare as simulator


class PublicResourceTests(unittest.TestCase):
    def test_source_markers_and_capacity(self):
        record = {
            "is_installed": "true",
            "is_renting": "true",
            "is_returning": "true",
            "num_bikes_available": "3",
            "num_docks_available": "4",
            "capacity": "8",
        }
        audit = Counter()
        self.assertEqual(d.quantities(record, audit), (3, 4))
        self.assertEqual(audit["unused"], 1)
        self.assertEqual(
            d.quantities(record | {"is_renting": "false"}, audit), (None, 4)
        )
        self.assertEqual(
            d.quantities(record | {"is_returning": "false"}, audit), (3, None)
        )
        self.assertEqual(
            d.quantities(record | {"is_installed": "false"}, audit), (None, None)
        )
        self.assertEqual(d.quantities(record | {"capacity": "6"}, audit), (None, None))
        self.assertEqual(
            d.quantities(record | {"num_bikes_available": "-1"}, audit), (None, None)
        )

    def test_zero_positive_and_quantity_crossings_exhaustive(self):
        for values in product(range(5), repeat=4):
            rows = list(zip(range(0, 20, 5), values, strict=True))
            for q in (1, 2, 3, 4):
                observed = d.observe([rows], q, 15)
                d.verify_counts(observed)
                real = [j for j, (a, b) in enumerate(pairwise(values)) if a < q <= b]
                flag = [
                    j for j, (a, b) in enumerate(pairwise(values)) if a == 0 and b > 0
                ]
                self.assertEqual(observed["entries"], len(real))
                self.assertEqual(observed["binaryHit"], len(set(real) & set(flag)))
                self.assertEqual(observed["binaryWrong"], len(set(flag) - set(real)))
                self.assertEqual(observed["partialEntry"], len(set(real) - set(flag)))
                self.assertEqual(
                    observed["thinMinutes"], 5 * sum(0 < n < q for n in values[:-1])
                )
                self.assertEqual(
                    observed["partialExit"],
                    sum(0 < b < q <= a for a, b in pairwise(values)),
                )

    def test_companion_tool_independent_same_price_cases(self):
        for values in product((None, 0, 1, 2, 4), repeat=3):
            raw = (
                ["ms,unit,shipping,available"]
                + [
                    f"{i * 1000},50,10,{v if v is not None else '?'}"
                    for i, v in enumerate(values)
                ]
                + ["3000,,,end"]
            )
            rows = simulator.parse("\n".join(raw).encode("ascii"))
            for q in (2, 4):
                result = simulator.compare(rows, q, 50 * q + 10, 0, 0)["methods"]
                observed = d.observe(
                    d.segments(list(enumerate(values)), 1, False), q, 2
                )
                self.assertEqual(result["units"]["timely"], observed["entries"])
                self.assertEqual(result["flag"]["timely"], observed["binaryHit"])
                self.assertEqual(result["flag"]["unsupported"], observed["binaryWrong"])

    def test_missing_late_and_short_durations(self):
        rows = [
            (0, 0),
            (5, 4),
            (10, 4),
            (25, 5),
            (40, 6),
            (55, 2),
            (60, 4),
            (80, 6),
            (95, None),
            (100, 1),
            (115, 4),
        ]
        runs = d.segments(rows, 15, False)
        self.assertEqual(list(map(len, runs)), [7, 1, 2])
        count = d.observe(runs, 4, 115)
        self.assertEqual(
            (count["entries"], count["atLimit"], count["eventualExtra"]), (3, 3, 1)
        )
        self.assertEqual((count["closed"], count["gap"], count["end"]), (1, 1, 1))
        self.assertEqual(
            (count["nextEnough"], count["nextGap"], count["nextEnd"]), (1, 1, 1)
        )
        self.assertEqual((count["retained30"], count["retained60"]), (1, 0))
        self.assertEqual((count["cooldown30"], count["cooldown60"]), (3, 2))
        self.assertEqual((count["repeat"], count["unlinkedRise"]), (2, 0))
        d.verify_counts(count)

    def test_initial_increase_is_not_a_duplicate(self):
        z = d.observe([[(0, 5), (5, 7), (10, 3), (15, 6), (20, 7)]], 4, 20)
        self.assertEqual(z["repeat"], 1)
        self.assertEqual(z["unlinkedRise"], 1)
        self.assertEqual(z["entries"], 1)
        self.assertEqual(z["partialExit"], 1)

    def test_threshold_signal_preserves_subscribed_quantities(self):
        pairs = list(product(range(10), repeat=2))
        data = {i: {0: (a, 0), 5: (b, 0)} for i, (a, b) in enumerate(pairs)}
        out = d.summary(data, 0)
        d.verify_market(out, {"rows": 200, "stations": 100})
        work = out["work"]
        for extra in (False, True):
            qty = (1, 2, 3, 4, 8) if extra else (1, 2, 4, 8)
            alerts = sum(any((a >= q) != (b >= q) for q in qty) for a, b in pairs)
            self.assertEqual(
                alerts, work["steps"] + (work["plusThree"] if extra else 0)
            )

    def test_positive_polling_average_against_brute_force(self):
        for n in range(1, 15):
            for lengths in ([1], [n], [1, 2], [2, 1, 3], [2, 2, 1, 1]):
                if sum(lengths) > n:
                    continue
                k = len(lengths)
                out = d.schedule(n, lengths)
                any_hit = first_hit = 0
                for phase in range(n):
                    calls = {(i * n + phase) // k for i in range(k)}
                    pos = 0
                    for length in lengths:
                        any_hit += bool(calls.intersection(range(pos, pos + length)))
                        first_hit += pos in calls
                        pos += length
                self.assertAlmostEqual(any_hit / n, out["sameAny"] / d.SCALE, places=5)
                self.assertAlmostEqual(
                    first_hit / n, out["sameFirst"] / d.SCALE, places=5
                )


class StoreTests(unittest.TestCase):
    def test_promotion_start_is_distinct_from_raising_ceiling(self):
        z = d.coles_book()
        q = 4
        new = d.Offer(d.base.ON, 100, q, True)
        for prev in (
            None,
            d.Offer(d.base.OFF, 100, 0, False),
            d.Offer(d.base.ON, 100, 1, True),
            d.Offer(d.base.ON, 100, 1, False),
            d.Offer(d.base.ON, 100, 4, False),
            new,
        ):
            d.assess(z, prev, new, q)
        for field in (
            "unknown",
            "held",
            "limitOnly",
            "sameLimitPrice",
            "both",
            "starts",
        ):
            self.assertEqual(z[field], 1)
        self.assertEqual(z["specialEnough"], 6)
        d.assess(z, new, d.Offer(d.base.ON, 100, 3, True), q)
        self.assertEqual(z["lostLimit"], 1)
        self.assertEqual(z["lossStillOne"], 1)

    def test_pins_and_invariant_corruption(self):
        obj = deepcopy(d.read())
        obj["dublin"]["202407"]["bikes"]["counts"]["4"]["binaryHit"] += 1
        with self.assertRaises(ValueError):
            d.verify(obj)
