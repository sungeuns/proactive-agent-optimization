"""Independent limits for the shared-host revision and capacity experiment."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_knock_scale as scale


class ScaleReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = json.loads(scale.REPORT.read_text(encoding="utf-8"))
        cls.cases = cls.book["cases"]

    def test_trace_rebuilt_and_traffic_conserved(self):
        self.assertEqual(self.book, scale.report())
        for case in self.cases.values():
            for p, row in case["policies"].items():
                with self.subTest(case=case["input"], policy=p):
                    self.assertEqual(
                        row["shared_total"],
                        sum(
                            row[k]
                            for k in (
                                "index_requests",
                                "subscribe_cancel",
                                "outbound_attempts",
                                "initial_reads",
                                "further_reads",
                            )
                        )
                        + 3 * row["cart_sessions"],
                    )
                    self.assertLessEqual(row["hits"], row["opportunities"])
                    self.assertEqual(row["hits"], row["cart_sessions"])
                    for ref in ("timer", "push"):
                        if ref in case["policies"]:
                            self.assertEqual(
                                row["hits"],
                                case["policies"][ref]["hits"]
                                - row["lost_from_" + ref]
                                + row["added_to_" + ref],
                            )

    def test_every_polling_phase_and_exclusive_cutoff(self):
        for period in (16, 17, 60, 300):
            self.assertEqual(self.book["all_phases"][str(period)]["successes"], 16)
            for phase in range(period):
                start = 6000 + phase + 5
                actual, _ = scale.replay(scale.Case(n=1), scale.Policy(period), [start])
                wait = (-(start - 5)) % period
                self.assertEqual(bool(actual), max(wait + 1, 5) + 3 < 20)
        # At t=0 an edit, at t=5 the fresh price, at t=8 the screen completes.
        for duration in (3, 4):
            hits, row = scale.replay(
                scale.Case(n=1, duration=duration), scale.POLICIES["push"], [5]
            )
            self.assertEqual(len(hits), duration - 3)
            self.assertEqual(row["expired_cart_queue"], 4 - duration)

    def test_held_boundary_and_shared_public_only(self):
        # 86400 / (300 s holding + 1 s request return), rounding up.
        self.assertEqual(scale.held_requests([]), 288)
        self.assertEqual(scale.held_requests([300, 300, 601]), 288)
        self.assertEqual(scale.held_requests([0, 0, 1]), 290)
        for n in (4, 8, 16, 128, 1024):
            with self.subTest(n=n):
                row = self.cases[f"spread_{n}"]["policies"]["push"]
                self.assertEqual((row["hits"], row["further_reads"]), (n, n * 3 // 2))
                self.assertEqual(row["shared_total"], 6 * n + 2)
                self.assertEqual(
                    row["eight_copies_if_no_contention"], 8 * (3 * n + 2) + 3 * n
                )
                triple = self.cases[f"spread_{n}"]["policies"]["triple"]
                self.assertEqual(
                    (triple["stale_notices"], triple["shared_total"]), (n, 7 * n + 2)
                )

    def test_second_read_protected_and_serialized_bodies(self):
        for case in self.cases.values():
            for policy in ("bound", "start", "start_late", "start_loss"):
                self.assertLessEqual(case["policies"][policy]["max_further_per_sku"], 2)
        for k, count in ((1, 16), (24, 1), (240, 0)):
            policies = self.cases[f"spread_noise_{k}"]["policies"]
            self.assertEqual(policies["bound"]["advanced_hits"], count)
            self.assertEqual(policies["start"]["advanced_hits"], 64)
            expected = sum(
                len(
                    json.dumps(
                        {"sku": f"OW-{i:04d}", "seq": v}, separators=(",", ":")
                    ).encode()
                )
                for i in range(128)
                for v in range(1, k + 1 + (i % 2 == 0))
            )
            self.assertEqual(policies["push"]["push_body_bytes"], expected)
            packed = policies["packet"]
            self.assertEqual(
                packed["push_body_bytes"],
                expected + packed["outbound_attempts"] + packed["revision_rows"],
            )
        burst = self.cases["burst_short"]["policies"]
        self.assertEqual(
            (burst["start"]["advanced_hits"], burst["start_late"]["advanced_hits"]),
            (88, 8),
        )

    def test_loss_can_hide_under_equal_hit_counts(self):
        case = scale.Case(n=1024, burst=True)
        exact, _ = scale.replay(case, scale.POLICIES["push"])
        missing, row = scale.replay(case, scale.POLICIES["loss"])
        self.assertEqual((len(exact), len(missing), row["lost"]), (608, 608, 128))
        self.assertEqual((len(exact - missing), len(missing - exact)), (24, 24))
        self.assertFalse(any(i % 8 == 0 for i, _ in missing))
        for key, expected in (("burst_short", 96), ("burst_offset", 0)):
            arms = self.cases[key]["policies"]
            self.assertEqual(arms["outage_backup"]["advanced_hits"], expected)
            self.assertEqual(arms["outage"]["advanced_hits"], 0)

    def test_independent_rates_and_deadlines(self):
        for key in (
            "burst_short",
            "burst_room",
            "burst_long",
            "burst_crowd",
            "burst_public",
            "burst_cart",
            "burst_both",
        ):
            params = self.cases[key]["input"]
            for name, width in (("push", 1), ("two", 2), ("eight", 8)):
                with self.subTest(key=key, name=name):
                    rate = min(
                        params["sku_rate"] * width * params["eligible"],
                        params["cart_rate"],
                    )
                    self.assertEqual(
                        self.cases[key]["policies"][name]["advanced_hits"],
                        min(512 * params["eligible"], (params["duration"] - 3) * rate),
                    )

    def test_whole_store_cosmetic_edit_and_packet_batching(self):
        rows = self.cases["burst_noise"]["policies"]
        self.assertEqual(rows["fifo"]["lost_from_timer"], 1)
        self.assertEqual(rows["push"]["lost_from_timer"], 0)
        self.assertEqual(rows["packet"]["outbound_attempts"], (1024 + 512) // 64)
        self.assertEqual(rows["push"]["hits"], rows["packet"]["hits"])
        self.assertEqual(rows["push"]["further_skus"], rows["packet"]["further_skus"])
        for k in (1, 24, 240):
            packet = self.cases[f"spread_noise_{k}"]["policies"]["packet"]
            self.assertEqual(packet["hits"], 128)
            self.assertLessEqual(packet["outbound_attempts"], k * 2 + 64)


if __name__ == "__main__":
    unittest.main()
