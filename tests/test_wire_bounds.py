"""Exhaustive grid cross-check independent of the sweep-line implementation."""

import json
import unittest

from optional import wire_bounds as model


class WireBounds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = model.report()

    def test_pinned_record(self):
        self.assertEqual(self.r, json.loads(model.OUT.read_bytes()))
        self.assertEqual(len(self.r["sha256"]), 12)
        self.assertEqual(self.r["eligible"], 9)
        self.assertEqual(set(self.r["negative"]), {"cancel", "above"})

    def test_integral_grid_and_nonoverlap(self):
        for key, data in self.r["fixed"].items():
            with self.subTest(key=key):
                rows = list(data["windows_ms"].values())

                def count(d, lag=0, start="saved", rows=rows):
                    return sum(
                        r["ready"] <= d <= r["latest"] and r[start] <= d + lag
                        for r in rows
                    )

                end = max(r["latest"] for r in rows)
                for name, step in (("best", 1), ("whole_seconds", 1000)):
                    counts = [count(d) for d in range(0, end + 1, step)]
                    self.assertEqual(max(counts), 6)
                    self.assertEqual(data[name]["possible"], 6)
                    self.assertEqual(
                        [step * i for i, c in enumerate(counts) if c == 6],
                        [
                            v
                            for lo, hi in data[name]["ranges_ms"]
                            for v in range(lo, hi + 1, step)
                        ],
                    )
                a, b = map(set, data["at_seconds"].values())
                self.assertEqual((len(a), len(b), len(a & b)), (6, 3, 0))
                self.assertEqual(a | b, set(data["windows_ms"]))
                for lag, score in data["ideal_variable"].items():
                    self.assertEqual(
                        max(count(d, int(lag), "scheduled") for d in range(end + 1)),
                        score["possible"],
                    )
                threshold = data["minimum_variable_delay_for_all_ms"]
                self.assertEqual(data["ideal_variable"]["1000"]["possible"], 6)
                self.assertEqual(data["ideal_variable"][str(threshold)]["possible"], 9)
                self.assertLess(
                    data["ideal_variable"][str(threshold - 1)]["possible"], 9
                )

    def test_all_pairs_include_failures(self):
        methods = self.r["methods"]
        self.assertEqual(len(self.r["pairs"]), 15)
        for key, pair in self.r["pairs"].items():
            left, right = key.split("/")
            full = [c for k in ("both", "left", "right", "neither") for c in pair[k]]
            self.assertEqual((len(full), len(set(full))), (9, 9))
            for side, m in (("left", left), ("right", right)):
                self.assertEqual(
                    set(pair["both"] + pair[side]), set(methods[m]["hits"])
                )
                self.assertEqual(
                    set(full) - set(methods[m]["hits"]), set(methods[m]["miss"])
                )
            self.assertEqual(pair["tenfold_either"], 0)
        self.assertEqual(self.r["pairs"]["regular/save"]["median_delta_ms"], 4002)
        filtered = self.r["pairs"]["filtered/save"]
        self.assertEqual(sum(v < 0 for v in filtered["delta_ms"].values()), 4)
        self.assertEqual(filtered["median_delta_ms"], -124)
        self.assertEqual(self.r["pairs"]["regular/active"]["neither"], [])
        self.assertEqual(self.r["pairs"]["active/plan"]["right"], ["blind"])

    def test_cost_and_controls(self):
        for k, row in self.r["methods"].items():
            self.assertEqual(row["controls"], {"cancel": "regular", "above": "above"})
            self.assertEqual(row["http"], 22 + 3 * row["carts"])
            self.assertLess(max(self.r["save_relative_to"][k].values()), 10)
        self.assertEqual(self.r["minimum_http_for_all_hits"], 47)
        self.assertEqual(self.r["methods"]["save"]["http"], 49)
        self.assertEqual(self.r["methods"]["save"]["visible_ms"], 67500)
        self.assertLess(self.r["save_relative_to"]["html"]["hits_per_byte"], 1)
