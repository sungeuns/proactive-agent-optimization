"""Verify recorded HTTP without opening a socket or decompressing source plates."""

import hashlib
import itertools
import unittest
from unittest.mock import patch

from optional import catch_renew_wire as w


class Encoding(unittest.TestCase):
    def test_union_is_shortest_of_three_lossless_selectors(self):
        for n in range(1, 10):
            for bits in itertools.product((0, 1), repeat=n):
                ids = [i for i, bit in enumerate(bits) if bit]
                if not ids:
                    continue
                rest = [i for i, bit in enumerate(bits) if not bit]
                expected = min(
                    (
                        b"+" + w.a.request(ids),
                        b"-" + w.a.request(rest),
                        b"*" + w.a.coded([(bit, 0) for bit in bits], 1),
                    ),
                    key=len,
                )
                raw = w.select(ids, n)
                self.assertEqual(raw, expected)
                self.assertEqual(w.positions(raw, n), ids)
        for ids in ([0, 255], list(range(255)), list(range(0, 256, 2))):
            self.assertEqual(w.positions(w.select(ids, 256), 256), ids)
        for malformed in (b"", b"+\0", b"*\x81", b"-\1\x40"):
            with self.subTest(raw=malformed), self.assertRaises(ValueError):
                w.positions(malformed, 3)

    def test_exact_http_204_and_digest(self):
        panel = w.Panel("2024-06-09", "2024-06-11", [[200, 150, 150]])
        m = w.Meter()
        self.assertEqual(
            m.call("/b/2024060920240611", panel.serve, b"\1\1"), (204, b"")
        )
        request = (
            b"POST /b/2024060920240611 HTTP/1.1\r\nHost: store.local\r\n"
            b"Content-Type: application/octet-stream\r\nContent-Length: 2\r\n\r\n\1\1"
        )
        reply = (
            b"HTTP/1.1 204 No Content\r\nDate: Tue, 11 Jun 2024 00:00:00 GMT\r\n"
            b"Cache-Control: private, no-store\r\n\r\n"
        )
        self.assertEqual(
            m.row(),
            [
                1,
                len(request),
                2,
                len(reply),
                0,
                1,
                0,
                hashlib.sha256(request + reply).hexdigest(),
            ],
        )

    def test_missing_and_falling_prices_preclude_a_no_change_response(self):
        panel = w.Panel(
            "2024-06-09",
            "2024-06-11",
            [[200, 150, 150], [200, 130, None], [200, 110, 111], [200, 190, 140]],
        )
        for prefix in ("/s", "/e"):
            reply = w.Meter().call(
                prefix + panel.path + "/000", panel.serve, conditional=prefix == "/e"
            )
            self.assertEqual(reply[0], 200)
            self.assertEqual(
                panel.unpack([0, 1, 2, 3], reply), [(0, 0), (2, 0), (1, 0), (3, 140)]
            )
        for code in (204, 304):
            with self.assertRaises(ValueError):
                panel.unpack([0, 1, 2, 3], (code, b""), tag=code == 304)
        for invalid in (
            "/p/2024060920240610",
            "/p" + panel.path + "/000",
            "/s" + panel.path + "/001",
        ):
            with self.assertRaises(ValueError):
                w.Meter().call(invalid, panel.serve)
        for query in (b"\1\1\1", b"\0", b"\1\5"):
            with self.assertRaises(ValueError):
                w.Meter().call("/b" + panel.path, panel.serve, query)


class Traffic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(w, "Pipe", side_effect=AssertionError),
            patch.object(w, "from_archive", side_effect=AssertionError),
        ):
            cls.data = w.verified()
        cls.days = cls.data["traffic"]["test"]

    def test_reconcile_original_candidate_lists(self):
        earlier = w.a.verify()
        for split, days in self.data["traffic"].items():
            for record, day, price in zip(
                earlier["frames"][split], days, self.data["prices"][split], strict=True
            ):
                self.assertEqual(price[:2], [record["date"], record["then"]])
                previous = record["cost"]["12"]
                self.assertEqual(day["issue"][4], previous["drops"][4])
                self.assertEqual(day["batch"][0], previous["batch"][0])
                self.assertEqual(day["cache"]["0"]["origin"][4], previous["drops"][3])
                self.assertEqual(day["batch"][5], day["saved"][5])
                self.assertEqual(day["saved"][5], day["conditional"][6])

    def test_incremental_and_actual_costs(self):
        self.assertEqual(sum(d["batch"][5] for d in self.days), 323)
        self.assertEqual(sum(d["conditional"][6] for d in self.days), 323)
        for arm, shop, user, total in (
            ("batch", 111793, 111793, 111793),
            ("saved", 70520, 70520, 70520),
            ("conditional", 86837, 86837, 86837),
            ("public", 11211, 129136, 130737),
            ("filter", 11211, 111793, 113394),
            ("union", 11211, 111793, 113394),
        ):
            r = w.cost(self.days, arm)
            self.assertEqual(
                (r["origin"], r["device"], r["total"]), (shop, user, total)
            )
            self.assertEqual(r["device_calls"], 416)
        self.assertEqual(
            w.cost(self.days, "public", fee="standalone")["origin_calls"], 423
        )
        self.assertEqual(w.cost(self.days, "public", fee="standalone")["origin"], 98150)
        # Adding just one overhead byte to every recheck changes the 10x conclusion.
        self.assertLess(111793, 11211 * 10)
        self.assertGreaterEqual(111793 + 416, 10 * (11211 + 7))

    def test_every_partition_and_crossing(self):
        for k in w.K:
            r = w.cost(self.days, "public", k)
            gets = sum(
                (d["batch"][0] + (k or 1000) - 1) // (k or 1000) for d in self.days
            )
            self.assertEqual(r["origin_calls"], gets)
            self.assertEqual(r["device"], 125864 + 8 * (416 - gets))
            self.assertEqual(w.cost(self.days, "union", k)["origin_calls"], gets)
            self.assertEqual(w.cost(self.days, "filter", k)["origin"], r["origin"])
        for arm, k in (("batch", 14), ("saved", 20), ("conditional", 16)):
            self.assertIsNone(w.crossing(self.days, "piggyback", arm, 10))
            self.assertEqual(w.crossing(self.days, "recheck", arm, 10), k)
            budget = w.cost(self.days, arm, fee="recheck")["origin"]
            self.assertGreater(w.projected(self.days, k - 1, 0) * 10, budget)
            self.assertLessEqual(w.projected(self.days, k, 0) * 10, budget)

    def test_changed_traffic_is_rejected(self):
        with patch.object(w, "PIN", "0" * 64), self.assertRaises(ValueError):
            w.verified()
        with (
            patch.dict(self.data["inputs"], {"codec": "0" * 64}),
            self.assertRaises(ValueError),
        ):
            w.audit(self.data)
