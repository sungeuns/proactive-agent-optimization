"""Independently assemble MQTT 5 frames and check offline historical accounting."""

import json
import unittest

from optional import mqtt_size as lab


def frame(header, body):
    n = len(body)
    data = bytearray([header])
    while n >= 128:
        data.append((n & 127) | 128)
        n >>= 7
    data.append(n)
    return data + body


def topic(label):
    return len(label).to_bytes(2, "big") + label


def publish(rows):
    body = json.dumps(rows, separators=(",", ":")).encode()
    wire = frame(0x33, topic(b"mx/s/0000000") + b"\0\1\0" + body)
    return len(wire + b"\x40\x02\0\1")


def exchange(filters, leave=False):
    items = b"".join(topic(f) + (b"" if leave else b"\1") for f in filters)
    packet_id = b"\0\1\0"
    request = frame(0xA2 if leave else 0x82, packet_id + items)
    reply = frame(
        0xB0 if leave else 0x90, packet_id + (b"\0" if leave else b"\1") * len(filters)
    )
    return len(request + reply)


class MqttSizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.OUT.read_bytes())
        cls.layouts = cls.report["layouts"]
        cls.cohorts = cls.report["cohorts"]

    def test_variable_integer_and_bounds(self):
        for n in (0, 127, 128, 16383, 16384, 2097151, 2097152):
            self.assertEqual(lab.packet(n), len(frame(0x33, bytes(n))))
        for bad in (-1, 128**4):
            with self.assertRaises(ValueError):
                lab.packet(bad)

    def test_subscribe_and_unsubscribe_with_multiple_batches(self):
        filters = [f"mx/s/{i:07}".encode() for i in range(65)]
        for n in (1, 8, 64, 65):
            parts = [filters[i : min(n, i + 64)] for i in range(0, n, 64)]
            sub = sum(exchange(p) for p in parts)
            cancel = sum(exchange(p, True) for p in parts)
            self.assertEqual(lab.control(n), sub)
            self.assertEqual(lab.control(n, False, True), sub * 2 + cancel)
        self.assertEqual(lab.control(65, True), exchange([b"mx/s/+"]))

    def test_snapshot_and_batch_bytes_against_serialized_messages(self):
        start, back = lab.BREAK, lab.RESUME
        series = {
            1: [(0, 109), (start, 9), (back, 8023)],
            2: [(0, 200), (start, 85)],
            3: [(0, 102)],
        }
        current = [[1, 0, 109], [2, 0, 200], [3, 0, 102]]
        paused = [[1, start, 9], [2, start, 85], current[-1]]
        after = [[1, back, 8023], *paused[1:]]
        encoded = lab.prepare(series, 0)
        modes = lab.measure(encoded, series, ["full", "split", "last"])
        for key in ("full", "split"):
            self.assertEqual(modes[key].initial, publish(current))
            self.assertEqual(modes[key].back, publish(paused))
            self.assertEqual(modes[key].changes, 3)
            self.assertEqual(modes[key].gap_changes, 2)
        self.assertEqual(modes["full"].live, publish(paused) + publish(after))
        self.assertEqual(modes["split"].live, publish(paused[:2]) + publish(after[:1]))
        self.assertEqual(modes["last"].back, publish([paused[1]]))
        self.assertEqual(modes["last"].owner, 2)
        self.assertEqual(modes["last"].messages, 3)
        self.assertEqual(lab.targets(encoded, series)[1], {1, 2})

    def test_last_does_not_recover_even_when_live_was_complete(self):
        h = {1: [(0, 60), (lab.BREAK, 51)], 2: [(0, 90), (lab.BREAK, 89)]}
        encoded = lab.prepare(h, 0)
        watch = {"all": set(h), "one": {1}}
        out = lab.layout(encoded, watch, watch, lambda _: 0, ["full", "last"])
        last = out["last"]
        self.assertEqual(last["exact"]["one"]["live_changes"], 2)
        self.assertEqual(last["recovered"]["one"]["revised"], 0)
        self.assertEqual(last["recovered"]["all"]["revised"], 1)
        self.assertEqual(out["full"]["exact"]["one"]["replay_rows"], 2)

    def test_reconcile_totals_and_scope(self):
        for design, info in self.layouts.items():
            for name, stats in info["exact"].items():
                cohort = self.cohorts[name]
                self.assertEqual(stats["total"], stats["initial"] + stats["live"])
                self.assertEqual(
                    stats["total_with_pause"],
                    stats["initial"] + stats["resume"] + stats["live_except_pause"],
                )
                self.assertGreaterEqual(stats["live_rows"], stats["live_changes"])
                self.assertGreaterEqual(stats["live_changes"], cohort["changes"])
                if not design.endswith("/last"):
                    self.assertGreaterEqual(stats["replay_rows"], cohort["watch"])
                if design == "item/full":
                    self.assertEqual(stats["live_changes"], cohort["changes"])
                    self.assertEqual(stats["replay_rows"], cohort["watch"])
            if design.endswith("/split"):
                full = self.layouts[design.replace("/split", "/full")]
                self.assertEqual(
                    info["publisher"], full["publisher"] + info["wildcard"]["live"]
                )

    def test_staged_bootstrap_and_filter_limits(self):
        pools = lab.staged(self.layouts, "4096")
        direct = self.layouts["item/full"]["exact"]["4096"]
        self.assertNotIn("item/full/exact", pools)
        self.assertNotIn("store/full/wildcard", pools)
        key = "item/full/exact + range100000/split/wildcard"
        row = pools[key][1]
        self.assertEqual((row["filters_peak"], row["windows"]), (65, 64))
        batch = [f"mx/s/{i:07}".encode() for i in range(64)]
        extra = exchange(batch, True) * 64 + exchange([b"mx/d/+"])
        self.assertEqual(row["initial"], direct["initial"] + extra)
        self.assertEqual(row["resume"], direct["resume"] + extra)
        for _, values in pools.values():
            self.assertLessEqual(values["filters_peak"], lab.FILTERS)

    def test_historical_baseline_and_aggregate_objective(self):
        self.assertEqual(self.cohorts["all"]["watch"], 176865)
        self.assertEqual(self.cohorts["all"]["changes"], 207580)
        self.assertEqual(self.cohorts["4096"]["revised_during_pause"], 992)
        self.assertEqual(self.layouts["mod256/last"]["recovered"]["4096"]["revised"], 8)
        for key in ("all", "4096", "near4096"):
            pools = lab.staged(self.layouts, key)
            for n, best in self.cohorts[key]["seller_and_subscribers"].items():
                self.assertEqual(
                    best["sum"],
                    min(seller + int(n) * r["total"] for seller, r in pools.values()),
                )
                self.assertEqual(
                    best["sum"], best["publisher"] + int(n) * best["subscriber"]
                )

    def test_switch_points_cover_previous_and_next_integer(self):
        pools = lab.staged(self.layouts, "all")
        points = self.cohorts["all"]["switches"]
        self.assertEqual(points[0]["receivers"], 1)
        for i, point in enumerate(points):
            count = point["receivers"]
            self.assertEqual(lab.best(pools, count)["design"], point["design"])
            if i:
                self.assertEqual(
                    lab.best(pools, count - 1)["design"], points[i - 1]["design"]
                )
        tied = {
            "a": (4, {"total": 1, "filters_peak": 1}),
            "b": (1, {"total": 2, "filters_peak": 1}),
        }
        self.assertEqual(lab.switches(tied)[1]["receivers"], 3)
