"""Check receipt sizes, independent heartbeat ranges and decision reversals."""

import json
import unittest
from itertools import product

from optional import refill_cost as cost


def chunk(text):
    return (f"{len(text):x}\r\n" + text + "\r\n").encode("ascii")


def body(row):
    return json.dumps(row, separators=(",", ":"))


def event(row):
    return len(chunk("data: " + body(row) + "\n\n"))


class RefillCost(unittest.TestCase):
    def test_direct_bytes_for_all_lengths_and_large_boundary(self):
        packet = cost.envelope()
        self.assertEqual(len(chunk(": keepalive\n\n")), packet["keep"])
        for p, t, n in product(range(1, 12), range(1, 12), range(1, 6)):
            if p > t:
                continue
            rows = [[i, 10**p - 1, 10**t - 1] for i in range(n)]
            tiny = body([28, rows])
            actual = [
                "meter-1",
                ["shop", "KR", "KRW", "winter"],
                0,
                28,
                1700100000000,
                1700100010000,
                2,
                [list(map(str, r)) for r in rows],
            ]
            calculated = cost.payload(packet, [1, 0, 1, n, len(tiny)], False)
            self.assertEqual(calculated, [event(actual)] * 2)
        self.assertEqual(cost.chunk(255), 6)
        self.assertEqual(cost.chunk(256), 7)

    def test_minimum_is_safe_for_equal_entire_packet_or_a_single_reference(self):
        unit = cost.envelope()
        prefix = ["next-1", 16, 1800000000000, 1800000001000, "x" * 43]
        self.assertEqual(event([*prefix, None]), 106)
        self.assertEqual(event([*prefix, [0]]), 105)
        self.assertEqual(unit["minimum"], 105)
        for tail in (None, [1], [0, 3], [1, 2, 3], [["4", "1", "1"]]):
            self.assertGreaterEqual(event([*prefix, tail]), unit["minimum"])

    def test_socket_totals_and_reject_any_unaccounted_response_byte(self):
        sample = cost.read(cost.WIRE, cost.WIRE_PIN)
        self.assertEqual(
            cost.measured(sample), {"refill": [228, 502], "repeat": [227, 502]}
        )
        for case in sample["cases"]:
            self.assertEqual(
                case["total"],
                case["start"]
                + case["get"]
                + case["finish"]
                + sum(len(chunk("data: " + "x" * p + "\n\n")) for p in case["payload"]),
            )
        sample["cases"][0]["response"] += 1
        sample["cases"][0]["total"] += 1
        with self.assertRaises(ValueError):
            cost.measured(sample)

    def test_exact_individual_interval_count_and_shared_bounds(self):
        for join in (0, 1, 2, 3, 5, 7, 9, 15):
            for p, q, r in product(range(4), repeat=3):
                dates = [p] * 3 + [q] * 3 + [r] * 4
                successes = [dates.count(i) for i in range(4)]
                limits = cost.intervals(2, successes, join)
                group = single = 0
                for i in range(3):
                    if (join >> i) % 4 != 3:
                        continue
                    for batch in (dates[:5], dates[5:]):
                        active = [t for t in batch if i < t]
                        group += bool(active)
                        single += len(active)
                self.assertEqual(limits["separate"], [single] * 2)
                self.assertLessEqual(limits["shared"][0], group)
                self.assertGreaterEqual(limits["shared"][1], group)

    def test_replay_tipping_costs_and_compare_every_equal_coverage_alternative(self):
        result = cost.build()
        self.assertEqual(result, cost.read(cost.OUT, cost.PIN))
        for table in result["cases"].values():
            for variants in table.values():
                for i, h in enumerate(cost.BEATS):
                    pairs = [
                        mode["traffic"][arm][i]
                        for mode in variants.values()
                        for arm in cost.ARMS
                    ]
                    self.assertLess(
                        max(x[1] for x in pairs), 10 * min(x[0] for x in pairs)
                    )
                    for mode in variants.values():
                        rates = mode["traffic"]
                        diff = [
                            a - b
                            for a, b in zip(
                                rates["repeat"][i], rates["refill"][i], strict=True
                            )
                        ]
                        self.assertEqual(diff, mode["repeatMinusRefill"])
                        self.assertEqual(
                            diff,
                            [
                                n - 730 * mode["extraOpens"]
                                for n in mode["thresholdNumerators"]
                            ],
                        )
                        for side, count in enumerate(mode["intervals"]):
                            self.assertEqual(
                                rates["refill"][i][side] - rates["refill"][0][side],
                                18 * count * h,
                            )
        always = result["cases"]["always"]
        main = always["item10"]["shared"]
        self.assertLess(main["simpleDifference"], 730 * main["extraOpens"])
        self.assertGreater(min(main["repeatMinusRefill"]), 0)
        self.assertLess(max(always["all"]["shared"]["repeatMinusRefill"]), 0)
        self.assertTrue(
            all(
                min(m["repeatMinusRefill"]) > 0
                for m in result["monthlyShared"].values()
            )
        )
