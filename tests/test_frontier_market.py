"""Independent checks of cap thresholds, fragment sizes and joining behavior."""

import json
import unittest
from collections import Counter
from itertools import product
from unittest.mock import patch

from optional import frontier_market as m
from tools.sale_times import Invalid


class FrontierMarket(unittest.TestCase):
    def test_any_first_and_second_hit_survive(self):
        # Every possible pair of caps on these rows has an equivalent pair
        # with thresholds at an actual observation.
        alphabet = (None, (5, 5), (4, 4), (3, 3), (3, 5), (2, 6), (2, 4))
        for rest in product(alphabet, repeat=4):
            path = [(5, 5), *rest]
            for j in (0, 1):
                if not path[j]:
                    continue
                masks = dict(zip(m.METHODS, m.policy(path, j), strict=True))
                rows = [
                    (i, entry)
                    for i, entry in enumerate(path)
                    if i > j and entry and entry[0] < path[j][0]
                ]
                for price, cost in {v for _, v in rows}:
                    chances = [i for i, (p, t) in rows if p <= price and t <= cost]
                    self.assertTrue(masks["change"] & 1 << chances[0])
                    self.assertTrue(masks["front"] & 1 << chances[0])
                    for i in chances[:2]:
                        self.assertTrue(masks["second"] & 1 << i)
                # Keeping a row requires some pair of limits for which
                # the row itself is among the first k qualifying ones.
                for k, method in enumerate(("front", "second"), 1):
                    for i, (p, t) in rows:
                        before = [
                            b for b, (a, c) in rows if b < i and a <= p and c <= t
                        ]
                        self.assertEqual(bool(masks[method] & 1 << i), len(before) < k)

    def test_either_minimum_can_miss_a_middle_offer(self):
        path = [(100, 100), (70, 95), (85, 85), (80, 90)]
        eligible, cheaper = m.goals(path, 0)
        self.assertEqual(eligible, 8)
        self.assertEqual(cheaper, 12)
        rows = dict(zip(m.METHODS, m.policy(path, 0), strict=True))
        self.assertEqual(rows["front"], 14)
        self.assertFalse(rows["either"] & eligible)

    def test_reusing_initial_group_misses_reenrollment(self):
        path = [(100, 100), (70, 70), None, (100, 100), (80, 80), (80, 80)]
        old = m.policy(path, 0)
        new = m.policy(path, 3)
        self.assertEqual(old[-2], 2)
        self.assertEqual(new[-2], 16)
        self.assertEqual(new[-1], 48)
        self.assertEqual(m.goals(path, 3), (48, 48))

    def test_threshold_waiver_and_unknowns(self):
        self.assertEqual(m.forecast(100, 100, 2), (100, 100))
        self.assertEqual(m.forecast(99, 100, 2), (99, 114))
        self.assertEqual(m.forecast(99, 100, 3), (99, 99))
        self.assertEqual(m.forecast(3, 10, 4), (3, 5))
        self.assertIsNone(m.forecast(None, 100, 2))

    def test_exact_uncompressed_payload_and_greedy_parts(self):
        def packet(rows):
            return json.dumps(
                [
                    "front-1",
                    ["market", "US", "USD", "winter"],
                    3,
                    5,
                    1800000000,
                    1800003600,
                    1,
                    rows,
                ],
                separators=(",", ":"),
            ).encode()

        h = len(packet([]))
        self.assertEqual(m.header("us", "winter", 3, 5, 1800000000, 1), h)
        rows = [[f"SKU{i:07}", str(i), str(i + 5)] for i in range(1, 202)]
        for cap in (len(packet(rows[:3])), len(packet(rows[:100])) - 1, 3072):
            for n in (1, 3, 4, 100, 200):
                counts = [0] * len(m.SIZES)
                with patch.object(m, "CAP", cap):
                    m.charge([len(m.compact(r)) for r in rows[:n]], h, 3, counts)
                buckets = [[]]
                for row in rows[:n]:
                    if len(packet([*buckets[-1], row])) > cap:
                        buckets.append([])
                    buckets[-1].append(row)
                split = sum(len(packet(g)) for g in buckets)
                size = len(packet(rows[:n]))
                extra = int(size > cap)
                self.assertEqual(
                    counts,
                    [
                        1,
                        n,
                        extra,
                        size + extra * len(packet(None)),
                        3,
                        3 * extra,
                        3 * (size + extra * len(packet(None))),
                        len(buckets),
                        split,
                        3 * len(buckets),
                        3 * split,
                        size,
                    ],
                )

    def test_multi_wave_packets_collapse_overlaps_only_for_the_publisher(self):
        paths = [
            ("SKU0000000", [(100, 100)] * 4 + [(80, 80), None, (70, 70)]),
            (
                "SKU0000001",
                [(100, 100), None, None, None, (80, 80), (90, 90), (80, 80)],
            ),
        ]
        totals = m.packet_summary()
        scores = {j: [[0] * len(m.METRICS) for _ in m.METHODS] for j in m.JOINS}
        joined = Counter()
        m.collect(paths, "us", "winter", list(range(9)), totals, scores, joined)
        self.assertEqual(joined, {0: 2, 3: 1, 5: 1})
        # Wave 0 emits two rows on step 4, one on step 6. Wave 3
        # emits both steps for the first item. Wave 5 has only the second.
        copies = totals[5]
        separate = copies["separate"][-2]
        combined = copies["union"][-2]
        self.assertEqual(separate[:2], [5, 6])
        self.assertEqual(combined[:2], [2, 4])
        self.assertEqual(combined[4], 7)
        self.assertEqual(separate[4], 7)
        self.assertGreater(combined[6], separate[6])

    def test_pub_and_device_burdens_reverse_at_lower_density(self):
        panels = json.loads(m.OUT.read_bytes())
        series = panels["per1000"]["union-front"]
        self.assertLess(series["100"][0], series["5"][0])
        self.assertGreater(series["100"][3], 10 * series["5"][3])
        for width, projections in series.items():
            rows = [
                d["packets"][width]["union"]["front"] for d in panels["panels"].values()
            ]
            expected = [
                sum(1000 * row["bytes"] + n * row["received"] for row in rows)
                for n in (1, 10, 100, 1000)
            ]
            self.assertEqual(expected, projections)

    def test_saved_panel(self):
        raw = m.OUT.read_bytes()
        self.assertEqual(m.PIN, m.digest(raw))
        d = json.loads(raw)
        m.validate(d)
        d["panels"]["winter"]["scores"]["3"]["front"]["first"] = -1
        with self.assertRaises(Invalid):
            m.validate(d)
