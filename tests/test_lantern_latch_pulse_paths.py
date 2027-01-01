"""Matched WooCommerce devices and HTTP accounting without opening a socket."""

import gzip
import hashlib
import tempfile
import unittest
from itertools import product
from pathlib import Path
from threading import Barrier, Lock
from types import SimpleNamespace
from unittest.mock import patch

from optional import lantern_latch_pulse_paths as paths


class PulsePaths(unittest.TestCase):
    series = "Shop-KR.01"

    def setUp(self):
        self.caps = {"SKU0000": 100000, "SKU0001": 100000}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.devices = {arm: root / arm for arm in paths.ARMS}
        self.shop = root / "publisher"
        self.seq = 0

    def publish(self, first, second):
        self.seq += 1
        raw = paths.lab.csv({"SKU0000": first, "SKU0001": second}, self.seq)
        self.at = paths.p.importer.read(raw)["at"]
        paths.p.publish(self.shop, self.series, raw)

    def read_all(self, after):
        docs = paths.make(self.shop, after)
        self.assertEqual(set(docs), set(paths.ARMS))
        current = paths.p.fetch(self.shop, 0)["prices"]
        self.assertEqual(docs["current_html"], current)
        self.assertEqual(docs["current_json"], current)
        self.assertEqual(docs["history_html"], paths.p.fetch(self.shop, after))
        self.assertEqual(
            docs["hybrid"],
            paths.p.fetch(self.shop, after, compact=True)
            if after and self.seq - after > 1
            else current,
        )
        pending = {}
        for arm, doc in docs.items():
            raw = paths.encode(arm, doc)
            parsed = paths.decode(arm, raw)
            self.assertEqual(parsed, doc)
            answer = paths.apply(
                arm,
                self.devices[arm],
                parsed,
                self.series,
                self.caps,
                self.seq,
                self.at,
                after,
            )
            self.assertFalse(answer["may_display"])
            self.assertEqual(answer["through"], self.seq)
            pending[arm] = answer["pending"]
        return pending

    def test_all_eight_threshold_paths_over_one_missed_publication(self):
        for initial, hidden, final in product((99000, 101000), repeat=3):
            with self.subTest(initial=initial, hidden=hidden, final=final):
                self.devices = {
                    arm: self.shop.parent / f"{arm}-{self.seq}" for arm in paths.ARMS
                }
                self.publish(initial, 101000)
                self.read_all(0)
                self.publish(hidden, 101000)
                self.publish(final, 101000)
                for arm, pending in self.read_all(self.seq - 2).items():
                    origin = None
                    if final < 100000:
                        if arm.startswith("current"):
                            if initial > 100000:
                                origin = self.seq
                        elif hidden > 100000:
                            origin = self.seq
                        elif initial > 100000:
                            origin = self.seq - 1
                    expected = {}
                    if origin is not None:
                        expected = {
                            "SKU0000": {
                                "origin": origin,
                                "through": self.seq,
                                "total": final,
                            }
                        }
                    self.assertEqual(pending, expected)

    def test_hidden_reentry_and_expiry_then_replay_after_ack(self):
        self.publish(99000, 102000)
        self.assertFalse(any(self.read_all(0).values()))
        self.publish(101000, 98000)
        self.publish(98000, 102000)
        self.publish(99000, 102000)
        pending = self.read_all(1)
        event = {"SKU0000": {"origin": 3, "through": 4, "total": 99000}}
        self.assertEqual(
            pending,
            {
                "current_html": {},
                "current_json": {},
                "history_html": event,
                "hybrid": event,
            },
        )
        self.assertEqual(self.read_all(1), pending)
        for device in self.devices.values():
            paths.p.ack(device, 4)
        self.assertFalse(any(self.read_all(1).values()))

    def test_current_observers_date_a_visible_crossing_at_their_return(self):
        self.publish(101000, 101000)
        self.read_all(0)
        self.publish(99000, 101000)
        self.publish(98000, 101000)
        for arm, work in self.read_all(1).items():
            origin = 3 if arm in ("current_html", "current_json") else 2
            self.assertEqual(
                work, {"SKU0000": {"origin": origin, "through": 3, "total": 98000}}
            )

    def test_adjacent_boundaries_refresh_cancellation_and_withdrawal(self):
        self.publish(101000, 100000)
        self.read_all(0)
        self.publish(100000, 99000)
        for work in self.read_all(1).values():
            self.assertEqual(
                work, {"SKU0000": {"origin": 2, "through": 2, "total": 100000}}
            )
        self.publish(99000, 99000)
        for work in self.read_all(2).values():
            self.assertEqual(
                work, {"SKU0000": {"origin": 2, "through": 3, "total": 99000}}
            )
        self.publish(101000, 99000)
        self.assertFalse(any(self.read_all(3).values()))
        for device in self.devices.values():
            paths.p.withdraw(device)
        self.publish(99000, 99000)
        for arm, doc in paths.make(self.shop, 4).items():
            answer = paths.apply(
                arm, self.devices[arm], doc, self.series, self.caps, 5, self.at, 4
            )
            self.assertEqual(answer["status"], "withdrawn")
            self.assertEqual(answer["pending"], {})

    def test_malformed_or_inconsistent_documents_do_not_advance_devices(self):
        self.publish(101000, 99000)
        self.read_all(0)
        self.publish(99000, 99000)
        self.publish(99000, 99000)
        for after in (True, -1, 3):
            with self.assertRaises(ValueError):
                paths.make(self.shop, after)
        with self.assertRaises(ValueError):
            paths.decode("unregistered", b"{}")
        for arm, doc in paths.make(self.shop, 1).items():
            raw = paths.encode(arm, doc)
            for bad in (b"", raw[:-1], raw + b"trailing"):
                with self.assertRaises(ValueError):
                    paths.decode(arm, bad)
            if arm.startswith("current"):
                del doc["SKU0000"]
            else:
                doc["steps"].pop(0)
            with self.assertRaises(ValueError):
                paths.apply(
                    arm, self.devices[arm], doc, self.series, self.caps, 3, self.at, 1
                )
        for work in self.read_all(1).values():
            self.assertEqual(work["SKU0000"]["total"], 99000)

    def test_four_parallel_gets_report_body_bytes_and_release_fixture(self):
        self.publish(101000, 99000)
        docs = paths.make(self.shop, 0)
        server = SimpleNamespace(
            server_address=("127.0.0.1", 9999), server_port=9999, round_lock=Lock()
        )
        gate = Barrier(4, timeout=3)
        check = self.assertEqual

        class Connection:
            def __init__(self, host, port, timeout):
                check((host, port), server.server_address)

            def request(self, method, path, headers):
                check((method, headers), ("GET", {"Accept-Encoding": "gzip"}))
                self.response = server.replies[path]
                gate.wait()

            def getresponse(self):
                arm, seq, at, body = self.response
                headers = {
                    "Content-Type": paths.mime(arm),
                    "X-Revision": str(seq),
                    "X-Observed-At": str(at),
                    "Content-Encoding": "gzip",
                }
                return SimpleNamespace(
                    status=200, getheader=headers.get, read=lambda n: body[:n]
                )

            def close(self):
                pass

        with patch.object(paths, "HTTPConnection", Connection):
            rows = paths.receive(
                server, docs, self.devices, self.series, self.caps, 1, self.at, 0
            )
        self.assertEqual(server.replies, {})
        self.assertEqual(set(rows), set(paths.ARMS))
        for arm, row in rows.items():
            raw = paths.encode(arm, docs[arm])
            self.assertEqual(row["raw"], len(raw))
            self.assertEqual(
                row["gzip"], len(gzip.compress(raw, compresslevel=6, mtime=0))
            )
            self.assertEqual(row["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(row["answer"]["status"], "enrolled")
            self.assertLessEqual(row["start"], row["fetched"])
            self.assertLessEqual(row["fetched"], row["end"])
        server.server_address = ("0.0.0.0", 9999)
        with self.assertRaises(ValueError):
            paths.receive(
                server, docs, self.devices, self.series, self.caps, 1, self.at, 0
            )
