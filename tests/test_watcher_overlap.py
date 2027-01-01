"""No network or original sessions needed to verify the published sharing model."""

import itertools
import json
import unittest
from collections import Counter
from datetime import date, timedelta

from optional import watcher_overlap as lab


def fixture(path, session=1, country=1, day=date(2020, 1, 1)):
    return [(day, n, country, session, model, 2, 10) for n, model in enumerate(path, 1)]


class WatcherOverlap(unittest.TestCase):
    def test_repeat_does_not_imply_revisit(self):
        days, totals = lab.collect(fixture("AABCAABB") + fixture("CCCC", 2))
        block = next(iter(days.values()))
        self.assertEqual(block["seen"], {(1, "A"): 1, (1, "B"): 1, (1, "C"): 2})
        self.assertEqual(block["repeat"], {(1, "A"): 1, (1, "B"): 1, (1, "C"): 1})
        self.assertEqual(block["return"], {(1, "A"): 1, (1, "B"): 1})
        self.assertEqual(block["first_return"], {(1, "A"): 1})
        self.assertEqual(totals["repeat_sessions"], 2)
        self.assertEqual(totals["return_sessions"], 1)
        with self.assertRaises(ValueError):
            lab.collect(fixture("A") + fixture("BB"))
        with self.assertRaises(ValueError):
            lab.collect([*fixture("A"), (*fixture("AA")[1][:-1], 9)])
        with self.assertRaises(ValueError):
            list(lab.rows(b"not the pinned archive"))

    def test_calendar_window_excludes_current_sessions(self):
        base = date(2020, 1, 1)
        sample = [
            r for i in range(29) for r in fixture("ABA", i, day=base + timedelta(i))
        ]
        sample.extend(fixture("BCB", 30, day=base + timedelta(28)))
        buckets, _ = lab.collect(sample)
        report = lab.long_run(buckets)
        self.assertEqual(report["snapshots"], 1)
        for days in (1, 7, 28):
            self.assertEqual(
                report["histograms"][f"first_return.{days}"]["market"], {str(days): 1}
            )
            self.assertEqual(report["bundles"][f"{days}.8"], [[3, days, 1]])
        del buckets[base + timedelta(1)]
        with self.assertRaises(ValueError):
            lab.long_run(buckets)

    def test_isolate_country_and_unknown_keys_even_on_one_page(self):
        rows = fixture("ABA", 1) + fixture("BAB", 2) + fixture("ABA", 3, 2)
        rows += fixture("ABA", 4, 12) + fixture("BAB", 5, 47)
        days, _ = lab.collect(rows)
        interests = next(iter(days.values()))["first_return"]
        self.assertEqual(lab.group_hist(interests, True), {1: 5})
        self.assertEqual(lab.group_hist(interests, False), {3: 1, 2: 1})
        self.assertEqual(
            lab.bundle_hist(interests, {"A": (0, 2), "B": (0, 2)}),
            {(2, 2): 1, (2, 1): 1, (1, 1): 2},
        )

    def test_occupancy_by_enumerating_all_choices(self):
        # Three watches independently enroll at 10% and pick one of four sizes.
        occupied = alone = 0
        for choices in itertools.product(range(5), repeat=3):
            groups = Counter(c for c in choices if c != 0)
            absent = choices.count(0)
            weight = 0.9**absent * 0.025 ** (3 - absent)
            occupied += len(groups) * weight
            alone += sum(v == 1 for v in groups.values()) * weight
        stats = lab.stats({"3": 1}, 10, 4)
        self.assertAlmostEqual(stats["public_factor"], 0.3 / occupied, places=6)
        self.assertAlmostEqual(stats["alone"], alone / 0.3, places=8)
        self.assertEqual(lab.mass(10, 0.5)[1], 0.5**9)
        self.assertEqual(lab.mass(64, 0.5)[2], 0.5**63)
        for n in (1, 9, 10, 63, 64, 65):
            self.assertEqual(lab.mass(n, 1), (n == 1, n >= 10, n >= 64))

    def test_request_savings_can_hide_overfetch(self):
        sample = lab.page_sensitivity({"one": [[20, 2, 1]]})["one.p100"]
        self.assertEqual(sample["public_factor"], 2)
        self.assertEqual(sample["rows_per_reader"], 10)
        self.assertEqual(sample["traffic_full"], 2.4)
        self.assertLess(sample["traffic_delta_1_percent"], 1)
        self.assertEqual(sample["with_one_cart_each"], 1.5)

    def test_aggregate_replay(self):
        data = json.loads(lab.REPORT.read_bytes())
        self.assertEqual(data["source"], lab.SOURCE)
        self.assertEqual(data["sha256"], lab.DIGEST)
        self.assertEqual(data["snapshots"], 107)
        self.assertEqual(data["totals"]["clicks"], 165474)
        self.assertEqual(data["totals"]["sessions"], 24026)
        self.assertEqual(data["totals"]["return_sessions"], 3578)
        self.assertEqual(data["totals"]["return_interests"], 7577)
        self.assertEqual(data["totals"]["models"], 217)
        projections = lab.summarize(data["histograms"])
        self.assertEqual(projections, data["projections"])
        bundles = lab.page_sensitivity(data["bundles"])
        self.assertEqual(bundles, data["page_sensitivity"])
        self.assertEqual(len(projections), 12)
        self.assertEqual(len(bundles), 36)
        for name, scenarios in projections.items():
            self.assertEqual(len(scenarios), 9)
            self.assertEqual(set(data["histograms"][name]), {"model", "market"})
            for stats in scenarios.values():
                self.assertGreaterEqual(
                    stats["public_factor"], stats["with_one_cart_in_ten"]
                )
                self.assertGreaterEqual(
                    stats["with_one_cart_in_ten"], stats["with_one_cart_each"]
                )
                self.assertLessEqual(stats["with_one_cart_each"], 3)
                self.assertLessEqual(stats["in_64_plus"], stats["in_10_plus"])
        for days in lab.DURATIONS:
            for rate in lab.RATES:
                single = projections[f"first_return.{days}"][f"market.p{rate}"]
                for width in (1, 8, 32, 217):
                    trial = bundles[f"{days}.{width}.p{rate}"]
                    self.assertEqual(single["watch_days"], trial["watch_days"])
                    if width == 1:
                        self.assertEqual(
                            single["public_factor"], trial["public_factor"]
                        )
        self.assertEqual(
            projections["return.28"]["market.p10"]["public_factor"], 1.434129
        )
        self.assertEqual(projections["return.28"]["market.p100"]["in_64_plus"], 0)
        self.assertEqual(bundles["28.217.p10"]["public_factor"], 11.113189)
        self.assertEqual(bundles["28.217.p10"]["traffic_full"], 3.010658)
