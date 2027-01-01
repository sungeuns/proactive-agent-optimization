"""Cross-check the interval projections against explicit watch state, offline only."""

import json
import random
import unittest
from unittest.mock import patch

from optional import beacon_history as h


def replay(lines, bins, schedule, mode):
    """Oracle changes the server version, then delivers events and checks the replica."""
    positions = [h.slot(i) % bins for i in range(len(lines))]
    latest = [line[0] for line in lines]
    seen = [0] * bins
    remote = seen.copy()
    local = seen.copy()
    reads = stale = exits = 0
    for j in range(1, 8):
        fresh = set()
        for i, line in enumerate(lines):
            if line[j - 1] == line[j]:
                continue
            b = positions[i]
            remote[b] += 1
            if line[j] > line[j - 1] and len(set(line[j:])) == 1:
                continue
            local[b] += 1
            latest[i] = line[j]
            fresh.add(i)
        if j - 1 in schedule:
            for i, b in enumerate(positions):
                if i in fresh:
                    continue
                if (local if mode == "gap" else seen)[b] != remote[b]:
                    reads += 1
                    latest[i] = lines[i][j]
            local, seen = remote.copy(), remote.copy()
        for i, line in enumerate(lines):
            stale += latest[i] != line[j]
            exits += latest[i] < line[0] <= line[j]
    return reads, stale, exits


class BeaconHistory(unittest.TestCase):
    def test_all_128_schedules_against_direct_client(self):
        rng = random.Random(1042)
        lines = [[rng.randrange(3) + 1 for _ in range(8)] for _ in range(20)]
        lines += [[2, 1, 2, 2, 2, 2, 2, 2], [1, 2, 2, 2, 2, 2, 2, 2], [1] * 8]
        panel = h.project(dict(enumerate(lines)))
        for mask in range(128):
            schedule = [j for j in range(7) if mask & 1 << j]
            lag = h.latency(panel["days"], schedule)
            for bins in (1, 16, 256):
                for mode in ("dirty", "gap"):
                    self.assertEqual(
                        (
                            h.checkpoint_reads(panel, schedule, mode, bins),
                            lag["stale_days"],
                            lag["exit_stale_days"],
                        ),
                        replay(lines, bins, schedule, mode),
                    )

    def test_pinned_evidence(self):
        report = h.report()
        panels = report["inputs"]["panels"]
        for name, values in (
            ("shift", (13918, 12420, 22, 1, 1, 1, 1)),
            ("malaysia", (39913, 29790, 29678, 7828, 2356, 23613, 6026)),
        ):
            p, c = panels[name], report["comparison"][name]
            lags = c["without_reconciliation"]
            self.assertEqual(
                (
                    p["initial"],
                    p["complete"],
                    c["changes"],
                    c["terminal_increases"],
                    c["terminal_exits"],
                    lags["stale_days"],
                    lags["exit_stale_days"],
                ),
                values,
            )
            self.assertEqual(c["calendar"]["1"][0]["stale_days"], 0)
            self.assertEqual(
                c["calendar"]["1"][0]["recovered"], c["terminal_increases"]
            )
            for bins in h.BUCKETS:
                dirty, gap = [c["daily"][f"{k}_{bins}"] for k in ("dirty", "gap")]
                self.assertGreaterEqual(dirty["unrelated"], gap["unrelated"])
                self.assertEqual(dirty["unrelated"], dirty["gets"] - c["changes"])
        self.assertEqual(panels["shift"]["ambiguous"], 1)
        self.assertEqual(panels["malaysia"]["source_rows"], 1912731)

    def test_cost_thresholds(self):
        for name, row in h.report()["comparison"].items():
            baseline = row["daily"]["daily"]["gets"]
            for m in row["daily"].values():
                self.assertLess(m["x_requests_with_enrollment"], 8)
                for factor in (10, 100):
                    threshold = m[f"min_price_bytes_for_{factor}x"]
                    if name == "malaysia":
                        self.assertIsNone(threshold)
                    if threshold is None:
                        self.assertLessEqual(baseline, factor * m["gets"])
                    else:
                        margin = baseline - factor * m["gets"]
                        self.assertLess(
                            margin * (threshold - 1), factor * m["body_bytes"]
                        )
                        self.assertGreaterEqual(
                            margin * threshold, factor * m["body_bytes"]
                        )

    def test_independent_generation_is_essential(self):
        for row in h.report()["comparison"].values():
            exact = row["daily"]["lost_plus_vector"]
            common = row["daily"]["shared_source_loss"]
            missed = row["terminal_increases"]
            self.assertEqual(exact["gets"] - common["gets"], missed)
            self.assertEqual(exact["body_bytes"], common["body_bytes"])
            self.assertEqual(
                exact["body_bytes_if_dropped_on_wire"] - exact["body_bytes"],
                12 * missed,
            )
            self.assertEqual(exact["stale_days"], 0)
            self.assertEqual(
                common["stale_days"], row["without_reconciliation"]["stale_days"]
            )
            self.assertEqual(exact["missed_at_end"], 0)
            self.assertEqual(common["missed_at_end"], missed)

    def test_projection_and_output_are_checked(self):
        for field in ("inputs", "comparison"):
            data = json.loads(h.OUT.read_bytes())
            data[field]["extra"] = 0
            with patch.object(h, "OUT") as fake:
                fake.read_bytes.return_value = json.dumps(data).encode()
                with self.assertRaises(ValueError):
                    h.report()
