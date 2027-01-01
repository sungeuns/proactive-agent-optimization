"""Bounded WSGI admission and byte equivalence. No live shop or socket."""

import base64
import gzip
import io
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from optional import catch_signal_load as lab
from optional.catch_signal_stage import Stage

wire = lab.wire


class Reader(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder).resolve() / "public"
        series = lab.tables(2)
        self.raw = [b""] + [next(series)[1] for _ in range(5)]
        self.app = Stage(lab.SERIES, self.path)
        self.original = wire.application(lab.SERIES, self.path)

    def advance(self, num):
        self.path.write_bytes(self.raw[num])
        self.app.refresh()

    def response(self, row, app=None, **fields):
        message = row if type(row) is bytes else lab.canonical(row)[:-1]
        env = lab.environ(message) | fields
        seen = []
        body = b"".join(
            (app or self.app)(env, lambda status, h: seen.append((int(status[:3]), h)))
        )
        self.assertEqual(len(seen), 1)
        code, headers = seen[0]
        self.assertEqual(
            dict(headers),
            {
                "Cache-Control": "no-store",
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(body)),
            },
        )
        if code != 200:
            self.assertEqual(body, b"")
        return code, body

    def equal(self, at, offset):
        old = self.raw[offset]
        row = wire.request(lab.SERIES, old)
        code, body = self.response(row)
        self.assertEqual(code, 200)
        self.assertEqual((code, body), self.response(row, self.original))
        expected = gzip.compress(self.raw[at][len(old) :], compresslevel=6, mtime=0)
        self.assertEqual(body, lab.packet(row, self.raw[at], at, expected))
        self.assertEqual(wire.unpack(old, row, body)[0], self.raw[at])
        return row, body

    def test_first_stale_and_ready(self):
        request = wire.request(lab.SERIES, b"")
        self.assertEqual(self.response(request), (503, b""))
        self.advance(1)
        self.equal(1, 0)
        self.equal(1, 1)
        self.app.refresh()
        self.assertEqual(len(self.app.log), 1)
        self.path.write_bytes(self.raw[2])
        self.assertEqual(self.response(request), (503, b""))
        self.app.refresh()
        self.equal(2, 0)
        self.equal(2, 1)
        self.equal(2, 2)
        self.assertEqual((self.app.hits, self.app.misses), (5, 0))

    def test_only_response_body_reused(self):
        self.advance(1)
        self.advance(2)
        a, one = self.equal(2, 1)
        b, two = self.equal(2, 1)
        self.assertNotEqual(a["nonce"], b["nonce"])
        self.assertNotEqual(one, two)
        self.assertEqual(one.split(b"\n", 1)[1], two.split(b"\n", 1)[1])
        with self.assertRaises(ValueError):
            wire.unpack(self.raw[1], a, two)

    def test_three_missing_through_fallback(self):
        for i in range(1, 6):
            self.advance(i)
        self.equal(5, 2)
        self.equal(5, 4)
        self.assertEqual((self.app.hits, self.app.misses), (1, 1))
        for prefix in (2, 4, 5, 0):
            row = wire.request(lab.SERIES, self.raw[prefix])
            self.assertEqual(self.response(row | {"prefix": "0" * 64}), (400, b""))
        for edge in (self.raw[1][:-1], self.raw[5] + b"\n"):
            self.assertEqual(self.response(wire.request(lab.SERIES, edge)), (400, b""))

    def test_old_prefix_or_file_change_rejected(self):
        self.advance(1)
        old = self.app.current
        request = wire.request(lab.SERIES, b"")
        self.path.write_bytes(self.raw[2].replace(b"99000", b"98000"))
        with self.assertRaises(ValueError):
            self.app.refresh()
        self.assertIs(self.app.current, old)
        self.assertEqual(self.response(request), (503, b""))
        with (
            patch.object(
                wire.wake.source, "load", side_effect=[self.raw[2], self.raw[3]]
            ),
            self.assertRaises(ValueError),
        ):
            self.app.refresh()
        self.assertIs(self.app.current, old)
        self.advance(3)
        self.equal(3, 1)
        self.assertEqual((self.app.hits, self.app.misses), (1, 0))

    def test_full_gate_releases_and_future_refused(self):
        self.advance(1)
        request = wire.request(lab.SERIES, b"")
        for _ in range(10):
            self.assertTrue(self.app.gate.acquire(blocking=False))
        self.assertEqual(self.response(request), (503, b""))
        for _ in range(10):
            self.app.gate.release()
        with patch.object(wire.wake, "millis", return_value=lab.WHEN * 1000 - 1):
            self.assertEqual(self.response(request), (400, b""))
        self.equal(1, 0)

    def test_frozen_request_boundary(self):
        self.advance(1)
        valid = wire.request(lab.SERIES, b"")
        for change in (
            {"series": "Other"},
            {"profile": "wrong"},
            {"version": "bad"},
            {"offset": False},
            {"offset": -1},
            {"nonce": "9" * 31},
            {"prefix": "-"},
            {"cap": 100000},
            {"sku": "SKU0000"},
        ):
            for app in (self.app, self.original):
                self.assertEqual(self.response(valid | change, app), (400, b""))
        for malformed in (
            b"{}",
            lab.canonical(valid),
            b"x" * 513,
            b'{"series":"A","series":"A"}',
        ):
            self.assertEqual(self.response(malformed), (400, b""))
        for change in (
            {"REQUEST_METHOD": "GET"},
            {"PATH_INFO": "/other"},
            {"SCRIPT_NAME": "x"},
            {"QUERY_STRING": "id=1"},
            {"wsgi.url_scheme": "http"},
            {"HTTP_COOKIE": "x"},
            {"HTTP_AUTHORIZATION": "x"},
            {"HTTP_TRANSFER_ENCODING": "chunked"},
            {"HTTP_CONTENT_ENCODING": "gzip"},
            {"CONTENT_LENGTH": "012"},
            {"HTTP_CACHE_CONTROL": "public"},
            {"wsgi.input": io.BytesIO()},
        ):
            self.assertEqual(self.response(valid, **change), (400, b""))
        self.equal(1, 0)


class Evidence(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = lab.read()

    def test_coverage(self):
        report = lab.grade(self.doc)
        for label in ("pair", "catalog"):
            arms = report[label]["arms"]
            for arm in lab.ARMS:
                self.assertEqual(arms[arm]["serial"]["ok"], 25)
                self.assertEqual(arms[arm]["summary"]["attempts"], 160)
                self.assertEqual(arms[arm]["total"]["attempts"], 185)
            self.assertEqual(arms["original_ten"]["summary"]["ok"], 160)
            self.assertEqual(arms["stage_ten"]["prepared"]["misses"], 40)
            self.assertEqual(arms["stage_ten"]["prepared"]["hits"], 145)

    def test_altered_evidence_rejected(self):
        base = self.doc["cases"]["pair"]
        for keys, value in (
            (("serial", 0, "stage_one", 0, 4), None),
            (("staged", "stage_one", "log", 0, "bytes"), 0),
            (("staged", "stage_ten", "log", 2, "stored"), 1),
            (("staged", "stage_ten", "hits"), 0),
            (("bursts", "cold", 2, "original_ten", 0, 1), False),
            (("bursts", "behind", 3, "original_ten", 2, 4), "0" * 64),
            (("bursts", "unchanged", 0, "original_ten", 5, 3), 503),
            (("bursts", "previous"), []),
        ):
            changed = deepcopy(base)
            item = changed
            for key in keys[:-1]:
                item = item[key]
            item[keys[-1]] = value
            with self.subTest(path=keys), self.assertRaises(ValueError):
                lab.grade_case("pair", changed)
        member = base64.b64decode(base["payloads"]["25/22"])
        for payload in (member[:-1], member + member, member[:-2] + b"\x00\x01"):
            changed = deepcopy(base)
            changed["payloads"]["25/22"] = base64.b64encode(payload).decode("ascii")
            with self.assertRaises(ValueError):
                lab.grade_case("pair", changed)
