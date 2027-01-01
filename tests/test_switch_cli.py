"""Independent review of the loopback seller command's retained evidence."""

import json
import unittest
from hashlib import sha256
from itertools import pairwise
from statistics import median

from optional import switch_cli
from tools.sale_times import Invalid

PIN = "ed0833abad32c43845f66ed1224a8ab749f1440b5aba95248d0b1e6103e06838"


class SellerCommand(unittest.TestCase):
    def setUp(self):
        raw = switch_cli.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), PIN)
        self.data = json.loads(raw)

    def test_reproducible_summary_and_elapsed_time(self):
        self.assertEqual(
            switch_cli.check(self.data),
            {
                "scans": 8,
                "completedBeforeEnd": 7,
                "savedToJsonMs": 1182,
                "revisions": [1, 2],
                "orders": 0,
            },
        )
        times = [b - a for a, b, _ in self.data["scans"]]
        self.assertEqual((min(times), median(times), max(times)), (944, 989, 1090))
        self.assertEqual(self.data["scans"][-1][1] - self.data["end"], 136)
        for actual, monotonic in zip(times, self.data["elapsedMs"], strict=True):
            self.assertLessEqual(abs(actual - monotonic), 2)

    def test_no_hook_and_exactly_two_distinct_snapshots(self):
        data = self.data
        self.assertEqual(data["orders"], 0)
        self.assertEqual(data["edit"]["events"], [])
        self.assertIsNone(data["edit"]["data"])
        self.assertEqual(data["initial"]["prices"], data["corrected"]["prices"])
        self.assertEqual(len(data["initial"]["prices"]), 100)
        changed = []
        for first, last in zip(
            data["initial"]["snapshot"]["items"],
            data["corrected"]["snapshot"]["items"],
            strict=True,
        ):
            self.assertEqual(first[:3], last[:3])
            if first[-1] != last[-1]:
                changed.append((first[0], first[-1], last[-1]))
        self.assertEqual(changed, [("X37", True, False), ("X38", False, True)])
        hashes = []
        for key in ("initial", "corrected"):
            wire = json.dumps(data[key]["snapshot"], separators=(",", ":")) + "\n"
            hashes.append(sha256(wire.encode()).hexdigest())
        scans = data["scans"]
        self.assertEqual(
            [d for _, _, d in scans], [hashes[0]] + [hashes[1]] * (len(scans) - 1)
        )
        self.assertLess(scans[2][1], data["end"])
        self.assertEqual(data["revisions"], [1, 2])
        for prev, cur in pairwise(scans):
            self.assertGreaterEqual(cur[0] - prev[1], 249)

    def test_projected_total_and_actual_guest_cart_threshold_crossing(self):
        data = self.data
        frames = data["streams"]["json"]["frames"]
        self.assertEqual(len(frames), 2)
        for revision, (key, (received, body)) in enumerate(
            zip(("initial", "corrected"), frames, strict=True), 1
        ):
            schema, market, step, scan, end, items, rates = json.loads(body)
            self.assertEqual(
                (schema, market, step, end),
                ("switch-1", ["shop", "KR", "KRW", "winter"], revision, data["end"]),
            )
            self.assertTrue(scan < received < end)
            self.assertEqual(len(items), 100)
            for pc, carts in data[key]["carts"].items():
                rule = next(r for r in rates if r[0] in (pc, "default"))
                for sku, price, total, fee in carts:
                    i = int(sku[1:])
                    ident, amount, flag = items[i]
                    self.assertEqual((ident, amount), (sku, price))
                    expected = 0 if int(amount) >= rule[3] else rule[1 + flag]
                    self.assertEqual(
                        (int(fee), int(total)), (expected, int(amount) + expected)
                    )
                    self.assertEqual(
                        int(total) <= 10000, pc == "63122" and i == 36 + step
                    )

    def test_three_formats_and_reconnect_only_latest(self):
        streams = self.data["streams"]
        self.assertEqual(set(streams), {"json", "html", "price", "again"})
        for key in ("html", "price"):
            self.assertEqual(len(streams[key]["frames"]), 2)
            rows = [body.split("<br>") for _, body in streams[key]["frames"]]
            changes = [i for i, (a, b) in enumerate(zip(*rows, strict=True)) if a != b]
            self.assertEqual(changes, [0, 39, 40] if key == "html" else [0])
        [(received, body)] = streams["again"]["frames"]
        self.assertEqual(body, streams["json"]["frames"][1][1])
        self.assertLessEqual(streams["json"]["frames"][1][0], received)
        self.assertLess(received, self.data["end"])
        for stream in streams.values():
            self.assertGreaterEqual(stream["stopped"], self.data["end"])

    def test_stale_metadata_and_repeated_revision_are_rejected(self):
        data = self.data
        data["streams"]["html"]["frames"][1][1] = data["streams"]["html"]["frames"][0][
            1
        ]
        with self.assertRaises(Invalid):
            switch_cli.check(data)
        data = json.loads(switch_cli.OUT.read_bytes())
        data["streams"]["json"]["frames"].append(data["streams"]["json"]["frames"][1])
        with self.assertRaises(Invalid):
            switch_cli.check(data)
