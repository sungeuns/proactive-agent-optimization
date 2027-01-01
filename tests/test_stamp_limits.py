"""Post-hoc per-device limits, calculated from the recorded guest carts."""

import json
import unittest
from hashlib import sha256

from tests.test_stamp import (
    METHODS,
    PLAN,
    RAW,
    ROOT,
    ZONES,
    decisions,
    first_window,
    timelines,
)

REPORT = ROOT / "results/stamp-limits.json"
CAPS = range(1, 16)


def limited_counts(tracks, visible):
    # The policies do not optimize for a limit. Each device stops at its own
    # cap. No later successful check may transfer credit into the first run.
    counts = {
        str(cap): {m: {"timely": 0, "found": 0, "checks": 0} for m in METHODS}
        for cap in CAPS
    }
    turns = 0
    for track in tracks:
        window = set(first_window(track))
        first = min(window.intersection(visible), default=None)
        stop = max(window) + 1 if window else len(track)
        for method, result in decisions(track, visible).items():
            for cap in CAPS:
                checked = result["stepsChecked"][:cap]
                row = counts[str(cap)][method]
                row["checks"] += sum(t < stop for t in checked)
                row["timely"] += first in checked
                row["found"] += not window.isdisjoint(checked)
                # The live loop keeps receiving after the scoring window,
                # until success, exhaustion or the final available turn.
                if len(checked) == cap or result["detected"] in checked:
                    turns += visible.index(checked[-1]) + 1
                else:
                    turns += len(visible)
    return counts, turns


class StampLimits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(RAW.read_bytes())
        cls.report = json.loads(REPORT.read_bytes())
        cls.stores = cls.report["stores"]

    def test_all_4320_store_region_visibility_method_limit_combinations(self):
        self.assertIs(self.report["exploratory"], True)
        self.assertEqual(self.report["plan"], sha256(PLAN.read_bytes()).hexdigest())
        self.assertEqual(self.report["source"], sha256(RAW.read_bytes()).hexdigest())
        self.assertEqual(len(self.stores), 2)
        self.assertEqual(len(self.raw["masks"]), 9)
        turns = 0
        for i, (shop, report) in enumerate(
            zip(self.raw["stores"], self.stores, strict=True)
        ):
            self.assertEqual(report.keys(), ZONES.keys())
            for zone, code in ZONES.items():
                tracks = timelines(shop, code)
                self.assertEqual(report[zone].keys(), self.raw["masks"].keys())
                for name, seen in self.raw["masks"].items():
                    expected, n = limited_counts(tracks, seen)
                    turns += n
                    rows = report[zone][name]
                    self.assertEqual(rows.keys(), expected.keys())
                    for cap, methods in expected.items():
                        with self.subTest(store=i, zone=zone, mask=name, cap=cap):
                            self.assertEqual(rows[cap], methods)
        self.assertEqual(self.report["turns"], turns)

    def test_mixed_two_checks_per_device_across_both_regions_of_each_store(self):
        expected = {
            "price": (6, 29),
            "change": (6, 27),
            "bit": (5, 20),
            "gap": (6, 29),
            "item": (7, 28),
            "stamp": (12, 27),
            "json": (12, 27),
            "full": (13, 13),
        }
        for shop in self.stores:
            for method, (found, checks) in expected.items():
                scores = [shop[zone]["mixed"]["2"][method] for zone in ZONES]
                total = tuple(
                    sum(x[field] for x in scores)
                    for field in ("timely", "found", "checks")
                )
                self.assertEqual(total, (found, found, checks), method)
            for cap, hits, cost in [("1", 2, 16), ("3", 13, 28), ("15", 13, 28)]:
                stamp = [shop[zone]["mixed"][cap]["stamp"] for zone in ZONES]
                self.assertEqual(sum(x["found"] for x in stamp), hits)
                self.assertEqual(sum(x["checks"] for x in stamp), cost)

    def test_saturation_matches_the_uncapped_first_window_including_delayed_hits(self):
        baseline = json.loads((ROOT / "results/stamp.json").read_bytes())["stores"]
        for full, limited in zip(baseline, self.stores, strict=True):
            for zone in ZONES:
                for mask, prior in full[zone].items():
                    for method, scores in prior["policies"].items():
                        expected = {k: scores[k] for k in ("timely", "found", "checks")}
                        self.assertEqual(limited[zone][mask]["15"][method], expected)
            counters = limited["special"]["all"]["15"]["change"]
            self.assertEqual((counters["timely"], counters["found"]), (4, 5))
            self.assertEqual(
                limited["default"]["endpoints"]["2"]["stamp"],
                {"timely": 0, "found": 0, "checks": 8},
            )


if __name__ == "__main__":
    unittest.main()
