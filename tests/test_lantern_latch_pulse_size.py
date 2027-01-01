"""Verify HTTP frame estimates, gzip payloads, aliases and aggregate invariants."""

import gzip
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

from optional import lantern_latch_pulse_size as s


def price_changes(*values):
    return [(v, 0) for v in values] + [(values[-1], 0)] * (22 - len(values))


def report(tracks):
    stats = s.empty()
    s.record(stats, tracks)
    s.finalize(stats)
    return stats


class Sizes(unittest.TestCase):
    def test_request_matches_ordinary_http_client_without_network(self):
        for path, tag in (
            ("/current", None),
            ("/current", '"11"'),
            ("/changes?after=15", None),
        ):
            client = HTTPConnection("127.0.0.1", 12345)
            sent = []
            client.send = sent.append
            headers = {"Accept-Encoding": "gzip"}
            if tag:
                headers["If-None-Match"] = tag
            client.request("GET", path, headers=headers)
            self.assertEqual(b"".join(sent), s.request(path, tag))
            client.close()

    def test_no_body_status_and_revision_metadata(self):
        self.assertEqual(
            s.response(3, 304, 0, '"1"'),
            b'HTTP/1.1 304 Not Modified\r\nX-Revision: 3\r\nETag: "1"\r\n\r\n',
        )
        head = s.p.checkpoint("Market", 3, s.FIRST + 2 * s.DAY, {"SKU0000": 152})
        header = s.response(3, 204, 0, head=head)
        self.assertIn(head[2].encode(), header)
        self.assertIn(str(head[1]).encode(), header)
        self.assertNotIn(b"Content-Length", header)
        self.assertNotIn(b"Content-Encoding", header)
        self.assertLess(len(s.response(3, 204, 0)), len(header))
        with self.assertRaises(ValueError):
            s.response(4, 204, 0, head=head)
        with self.assertRaises(ValueError):
            s.response(3, 304, 15, '"1"')

    def test_empty_days_preserve_publishing_and_header_costs(self):
        stats = report([price_changes(99)])
        self.assertEqual((stats["empty"], stats["changes"]), (21, 0))
        modes = stats["modes"]
        self.assertEqual(modes["current"]["total"]["cached"], 21)
        for k in ("original", "compact"):
            self.assertGreater(modes[k]["updates"]["gzip_bytes"], 0)
            self.assertEqual(modes[k + "_204"]["updates"]["no_content"], 21)
        for k in ("current", "compact_204", "compact_floor"):
            u = modes[k]["updates"]
            self.assertEqual(u["gzip_bytes"], 0)
            self.assertEqual(
                u["total_bytes"], u["request_bytes"] + u["response_headers"]
            )
            self.assertEqual(u["requests"], 21)
        self.assertLess(
            modes["current"]["total"]["total_bytes"],
            modes["compact_204"]["total"]["total_bytes"],
        )

    def test_equal_total_and_returning_price(self):
        a = price_changes(199, 199, 100, 199)
        a[1] = (99, 100)
        modes = report([a])["modes"]
        self.assertEqual(modes["current"]["total"]["cached"], 19)
        self.assertEqual(modes["original_204"]["updates"]["no_content"], 19)
        self.assertEqual(
            modes["current"]["total"]["gzip_bytes"],
            sum(
                len(
                    gzip.compress(
                        b'{"SKU0000":' + str(x).encode() + b"}",
                        compresslevel=6,
                        mtime=0,
                    )
                )
                for x in (199, 100, 199)
            ),
        )
        self.assertEqual(modes["original"]["init"], modes["compact"]["init"])

    def test_sparse_and_dense_documents_must_round_trip(self):
        tracks = [price_changes(200, 200, 199) for _ in range(40)]
        tracks[0] = price_changes(200, 210, 199)
        stats = report(tracks)
        self.assertEqual(stats["changes"], 41)
        self.assertEqual(stats["sparse"] + stats["dense"] + stats["v1"], 21)
        modes = stats["modes"]
        self.assertLess(
            modes["compact"]["updates"]["gzip_bytes"],
            modes["original"]["updates"]["gzip_bytes"],
        )
        with (
            patch.object(s.wire, "expand", return_value={}),
            self.assertRaises(ValueError),
        ):
            report(tracks)

    def test_pinned_cases_and_tampering(self):
        doc = s.read()
        all_groups = s.combined(d["total"] for d in doc["runs"].values())
        self.assertEqual((all_groups["groups"], all_groups["empty"]), (5650, 111234))
        for blocks in all_groups["modes"].values():
            self.assertEqual(blocks["total"]["requests"], 5650 * 22)
        doc["runs"]["1"]["total"]["modes"]["current"]["updates"]["cached"] -= 1
        with self.assertRaises(ValueError):
            s.check(doc)
