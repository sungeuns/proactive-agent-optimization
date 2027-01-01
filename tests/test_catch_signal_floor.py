"""Check application-byte accounting against actual offline protocol encoders."""

import gzip
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from optional import catch_signal_floor as floor
from tools import offerwatch_catch_sync as wire


class SignalFloor(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = floor.hour.read(False)
        cls.meta = floor.merchant(cls.doc)
        cls.result = floor.report()

    def test_every_cursor_against_real_request_and_packet(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        path = root / "public.jsonl"
        raw = b""
        for i, line in enumerate(self.doc["journal"].encode().splitlines(True), 1):
            before = raw
            raw += line
            path.write_bytes(raw)
            for prior in (before, raw):
                request = wire.request(floor.SERIES, prior)
                coded = wire.wake.encode(request)
                packet = wire.packet(floor.SERIES, path, coded)
                header, remainder = packet.split(b"\n", 1)
                self.assertEqual(prior + gzip.decompress(remainder), raw)
                self.assertEqual(
                    floor.sizes(len(prior), self.meta[i]), (len(coded), len(header) + 1)
                )
        self.assertEqual(len(self.meta), 25)

    def test_four_disjoint_sums_and_optimistic_ceiling(self):
        expected = {
            "event-1": (12145, 3750, 61517, 33916, 10),
            "echo-1": (12520, 4125, 62267, 34862, 11),
            "event-10": (121450, 37500, 615170, 339160, 98),
            "echo-10": (125200, 40875, 622295, 348049, 108),
        }
        self.assertEqual(set(self.result), set(expected))
        for name, (sse, checks, total, alternate, timely) in expected.items():
            with self.subTest(group=name):
                r = self.result[name]
                n = int(name.split("-")[1])
                self.assertEqual(r["sse"], sse)
                self.assertEqual(r["check_request"] + r["check_reply"], checks)
                self.assertEqual(r["advance_request"] + r["advance_header"], 13411 * n)
                self.assertEqual(r["same_request"] + r["same_header"], 32211 * n)
                self.assertEqual(r["floor"], total)
                self.assertEqual(r["without_same_with_fields"], alternate)
                self.assertEqual(r["timely"], timely)
                self.assertEqual(r["poll_timely"], 11 if n == 1 else 108)
                self.assertEqual(r["budget_100"], 32001 if n == 1 else 330288)
                self.assertTrue(r["over_budget"])
                self.assertGreater(r["without_same_with_fields"], r["budget_100"])
                self.assertLess(r["floor"], r["measured_bytes"])
                self.assertEqual(r["max_ratio"], round(r["poll_bytes"] / total, 4))
        self.assertEqual(self.result["echo-10"]["retry_same"], 396)
        self.assertEqual(self.result["event-10"]["retry_same"], 356)

    def test_no_credit_for_failed_reads_or_reconnect_markers(self):
        record = floor.hour.expand(self.doc["devices"]["echo-1-0"])
        expected = floor.count(record, self.meta)
        extra = deepcopy(record)
        extra["hints"].append([1, 0, 0])
        extra["rounds"][0]["reads"].insert(0, [1, "open", 0, 2])
        self.assertEqual(floor.count(extra, self.meta), expected)
        for bad in ("advance", "repair", "frame"):
            broken = deepcopy(record)
            if bad == "advance":
                broken["rounds"][0]["reads"][0][2] = 2
            elif bad == "repair":
                read = next(r for r in broken["rounds"][0]["reads"] if r[1] == "repair")
                read[1] = "open"
            else:
                broken["hints"].append([1, 26, 0])
            with self.subTest(malformed=bad), self.assertRaises(ValueError):
                floor.count(broken, self.meta)

    def test_server_cross_checks_cannot_be_bypassed_by_hiding_a_result(self):
        record = floor.hour.expand(self.doc["devices"]["echo-1-0"])
        counts = floor.count(record, self.meta)
        stat = self.doc["stats"]["echo-1"] | {
            "success": 85,
            "hints": 768,
            "responses": 22,
        }
        control = self.doc["stats"]["poll-1"] | {"timely": 11}
        stat["timely"] = 11
        self.assertEqual(floor.bound(counts, stat, control), self.result["echo-1"])
        for key in (
            "sync",
            "success",
            "bad",
            "busy",
            "check",
            "frames",
            "responses",
            "hints",
            "rx",
            "tx",
        ):
            replacement = 0 if key in ("rx", "tx") else stat[key] + 1
            with self.subTest(field=key), self.assertRaises(ValueError):
                floor.bound(counts, stat | {key: replacement}, control)
