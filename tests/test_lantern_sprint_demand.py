"""Compare the demand equations with finite host assignments."""

import itertools
import math
import unittest
from collections import Counter

from optional import lantern_sprint_demand as demand


class ServiceGrouping(unittest.TestCase):
    def test_sharing_across_zones_by_event_and_service(self):
        events = [[(1, "a"), (1, "a"), (2, "a"), (1, "b")], [(1, "a")]]
        self.assertEqual(demand.by_field(events, 1), (3, 10))
        self.assertEqual(demand.forecast(events, 1, 1), (2, 7))

    def test_exact_small_occupancy(self):
        for hosts in (2, 3, 4):
            for share in (0, 0.8):
                probabilities = (
                    [share] + [(1 - share) / (hosts - 1)] * (hosts - 1)
                    if share
                    else [1 / hosts] * hosts
                )
                for n in range(1, 6):
                    exact = math.fsum(
                        len(set(case)) * math.prod(probabilities[i] for i in case)
                        for case in itertools.product(range(hosts), repeat=n)
                    )
                    self.assertAlmostEqual(demand.occupied(n, hosts, share), exact)

    def test_service_thresholds_and_dominant_service_bound(self):
        events = demand.groups(demand.trial.load("repeat")["record"])
        zone_counts = [n for e in events for n in Counter(v[0] for v in e).values()]
        self.assertEqual(
            (len(events), len(zone_counts), sum(zone_counts)), (13, 22, 250)
        )
        record = demand.model()
        self.assertEqual(demand.canonical(record), demand.OUT.read_bytes())
        for copies in (1, 10):
            for share in (0, 0.8):
                for ratio in (10, 100):
                    thresholds = record[f"{copies}x-{share}"]["first"][str(ratio)]
                    for index, k in enumerate(thresholds):
                        goal = demand.PUBLIC[index] * ratio
                        if k is None:
                            # The leading service handles at most one request per
                            # event and per zone. All other watches may separate.
                            leading = 13 if index == 0 else 48
                            bound = (leading if share else 0) + (1 - share) * copies * (
                                250 if index == 0 else 750
                            )
                            self.assertLess(bound, goal)
                        else:
                            self.assertLess(
                                demand.forecast(events, k - 1, copies, share)[index],
                                goal,
                            )
                            self.assertGreaterEqual(
                                demand.forecast(events, k, copies, share)[index], goal
                            )
