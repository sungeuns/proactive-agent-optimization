"""No listener, live merchant, or checkout. Compare each response byte."""

import base64
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from optional import catch_signal_return as trial

lab = trial.lab
wire = trial.wire


class Requests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder).resolve() / "journal"
        self.history = [b""] + [raw for _, raw in lab.tables(2)]
        self.apps = [
            trial.Returning(lab.SERIES, self.path, shared=mode)
            for mode in (False, True)
        ]
        self.shared = self.apps[1]
        self.original = wire.application(lab.SERIES, self.path)

    def advance(self, rev):
        self.path.write_bytes(self.history[rev])
        for app in self.apps:
            app.refresh()

    def row(self, i):
        return wire.request(lab.SERIES, self.history[i])

    def invoke(self, app, row, **extra):
        data = row if type(row) is bytes else lab.canonical(row)[:-1]
        _, _, _, headers, body = lab.exercise(app, lab.environ(data) | extra, None)
        return trial.verify(headers, body), body

    def check(self, app, prior, rev):
        row = self.row(prior)
        status, body = self.invoke(app, row)
        self.assertEqual(status, 200)
        self.assertEqual((status, body), self.invoke(self.original, row))
        raw = self.history[rev]
        self.assertEqual(wire.unpack(self.history[prior], row, body)[0], raw)
        return row, body

    def test_every_position_binds_new_request(self):
        for rev in range(1, 26):
            self.advance(rev)
        for app in self.apps:
            self.assertEqual(len(app.log), 1)
            for i in range(26):
                one, a = self.check(app, i, 25)
                two, b = self.check(app, i, 25)
                self.assertNotEqual(one["nonce"], two["nonce"])
                self.assertNotEqual(a, b)
                self.assertEqual(a.split(b"\n", 1)[1], b.split(b"\n", 1)[1])
                with self.assertRaises(ValueError):
                    wire.unpack(self.history[i], one, b)
        self.assertEqual(sum(slot.reused for slot in self.shared.slots), 23)
        self.assertEqual(len(self.shared.slots), 8)
        self.assertEqual(len(self.apps[0].slots), 0)

    def test_concurrent_miss_compresses_once(self):
        self.advance(25)
        requests = [self.row(22) for _ in range(10)]
        gate = threading.Barrier(len(requests))
        with (
            ThreadPoolExecutor(10) as pool,
            patch.object(trial, "compress", wraps=trial.compress) as compressor,
        ):
            jobs = [
                pool.submit(
                    lab.exercise,
                    self.shared,
                    lab.environ(lab.canonical(row)[:-1]),
                    gate,
                )
                for row in requests
            ]
            for row, job in zip(requests, jobs, strict=True):
                headers, body = job.result()[3:]
                self.assertEqual(trial.verify(headers, body), 200)
                self.assertEqual(
                    wire.unpack(self.history[22], row, body)[0], self.history[25]
                )
            self.assertEqual(compressor.call_count, 1)
        self.assertEqual(sum(slot.reused for slot in self.shared.slots), 9)

    def test_file_swap_during_compression_is_a_hold(self):
        self.advance(23)
        original_compress = trial.compress
        for i, app in enumerate(self.apps, 23):

            def replace(data, upcoming=i + 1):
                self.path.write_bytes(self.history[upcoming])
                return original_compress(data)

            row = self.row(12)
            with patch.object(trial, "compress", side_effect=replace):
                self.assertEqual(self.invoke(app, row), (503, b""))
            self.assertEqual(self.invoke(app, row), (503, b""))
            self.advance(i + 1)
            self.check(app, 12, i + 1)

    def test_warm_slot_does_not_cross_a_revision(self):
        request = self.row(4)
        for app in self.apps:
            self.assertEqual(self.invoke(app, request), (503, b""))
        self.advance(21)
        self.check(self.shared, 4, 21)
        for i in range(22, 26):
            self.path.write_bytes(self.history[i])
            for app in self.apps:
                self.assertEqual(self.invoke(app, request), (503, b""))
            self.advance(i)
            for app in self.apps:
                self.check(app, 4, i)
        self.assertEqual(sum(slot.reused for slot in self.shared.slots), 0)
        self.path.write_bytes(self.history[25].replace(b"99000", b"99999"))
        for app in self.apps:
            with self.assertRaises(ValueError):
                app.refresh()
            self.assertEqual(self.invoke(app, request), (503, b""))

    def test_warm_does_not_relax_checks(self):
        self.advance(25)
        good = self.row(22)
        # Alter the leading digit so a false prefix would still target the
        # same slot if the caller skipped validation on a hit.
        first = "1" if good["prefix"][0] == "0" else "0"
        bad = first + good["prefix"][1:]
        for app in self.apps:
            self.check(app, 22, 25)
            for key, env in trial.invalid(self.history, "small", "test"):
                with self.subTest(invalid=key):
                    self.assertEqual(
                        trial.verify(*lab.exercise(app, env, None)[3:]), 400
                    )
            for invalid in (
                good | {"prefix": bad},
                good | {"offset": len(self.history[23])},
                good | {"prefix": lab.digest(self.history[23])},
                good | {"offset": -1},
                good | {"offset": wire.seller.MAX_FILE + 1},
                good | {"nonce": "A" * 32},
                good | {"sku": "SKU0000"},
                b'{"version":"x","version":"x"}',
                b"x" * 513,
            ):
                self.assertEqual(self.invoke(app, invalid), (400, b""))
            for fields in (
                {"REQUEST_METHOD": "GET"},
                {"PATH_INFO": "/extra"},
                {"SCRIPT_NAME": "/test"},
                {"QUERY_STRING": "x"},
                {"HTTP_AUTHORIZATION": "x"},
                {"wsgi.url_scheme": "http"},
                {"HTTP_CONTENT_ENCODING": "gzip"},
                {"HTTP_TRANSFER_ENCODING": "chunked"},
                {"HTTP_CACHE_CONTROL": "public"},
                {"CONTENT_LENGTH": "050"},
                {"CONTENT_TYPE": "text/plain"},
            ):
                self.assertEqual(self.invoke(app, good, **fields), (400, b""))
            with patch.object(wire.wake, "millis", return_value=lab.WHEN * 1000 - 1):
                self.assertEqual(self.invoke(app, good), (400, b""))
            with patch.object(wire, "BOUND", 1):
                self.assertEqual(self.invoke(app, good), (400, b""))
            self.check(app, 22, 25)


class Capacity(TestCase):
    def test_full_retention_and_one_byte_over(self):
        # Isolate exact byte accounting from the local deflater's choices.
        slots = [trial.Slot() for _ in range(trial.SLOTS)]
        at_limit = [bytes([i]) * trial.MAX_MEMBER for i in range(len(slots))]
        for i, slot in enumerate(slots):
            first = SimpleNamespace(raw=b"a", digest=lab.digest(b"a"))
            second = SimpleNamespace(raw=b"b", digest=lab.digest(b"b"))
            over = at_limit[i] + b"!"
            with patch.object(trial, "compress", side_effect=[at_limit[i], over]):
                self.assertEqual(slot.get(first, 0), at_limit[i])
                self.assertEqual(slot.get(second, 0), over)
                self.assertEqual(slot.get(first, 0), at_limit[i])
                self.assertEqual(slot.reused, 1)
        self.assertEqual(sum(len(slot.data) for slot in slots), 131072)

    def test_bypass_input_output_and_constant_retention(self):
        slot = trial.Slot()

        def record(suffix):
            raw = b"held" + suffix
            return SimpleNamespace(raw=raw, digest=lab.digest(raw))

        within = record(b"a" * trial.MAX_INPUT)
        stored = slot.get(within, 4)
        self.assertEqual(slot.get(within, 4), stored)
        for large in (
            b"a" * (trial.MAX_INPUT + 1),
            random.Random(45).randbytes(trial.MAX_INPUT),
        ):
            item = record(large)
            self.assertEqual(slot.get(item, 4), lab.compress(large))
            self.assertEqual(slot.data, stored)
            self.assertEqual(slot.key, (within.digest, 4))
            self.assertEqual(slot.reused, 1)
        for i in range(128):
            item = record(str(i).encode())
            self.assertEqual(slot.get(item, 4), lab.compress(str(i).encode()))
            self.assertLessEqual(len(slot.data), 16384)
            self.assertEqual(slot.key, (item.digest, 4))
        self.assertEqual(trial.SLOTS * trial.MAX_MEMBER, 131072)


class Evidence(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.archive()

    def test_matched_arms_and_hits(self):
        for report in trial.grade(self.doc).values():
            self.assertEqual(report["reused"]["same_first"], 36)
            self.assertEqual(report["reused"]["same_repeat"], 40)
            self.assertEqual(report["reused"]["mixed_first"], 0)
            self.assertLessEqual(report["peak_extra"], 131072)
            for key, arm in report["arms"].items():
                self.assertEqual(arm["bursts"]["attempts"], 240)
                self.assertEqual(arm["total"]["attempts"], 265)
                if key != "stage_ten":
                    self.assertEqual(arm["total"]["ok"], 265)

    def test_forged_responses_and_cache_records(self):
        base = self.doc["cases"]["pair"]
        replacement = base["calls"]["22/same_first"]["direct"][0][4]
        encoded = base["payloads"]["22/19"]
        double = base64.b64encode(base64.b64decode(encoded) * 2).decode("ascii")
        for keys, value in (
            (("stale", "direct"), 200),
            (("invalid", "shared", "prefix"), 200),
            (("payloads", "22/19"), double),
            (("calls", "22/same_first", "direct", 1, 4), replacement),
            (("calls", "22/same_first", "shared", 0, 2), False),
            (("calls", "22/mixed_first", "direct"), []),
            (("calls", "22/mixed_repeat", "shared", 0, 3), 503),
            (("logs", "shared", 1, "stored"), 0),
            (("slots", "22/same_first", "hits"), 10),
            (("slots", "22/same_repeat", "stored"), 0),
            (("slots", "22/mixed_repeat", "members"), [None] * 8),
            (("slots", "25/ready_repeat", "members"), [None] * 7),
        ):
            changed = deepcopy(base)
            item = changed
            for k in keys[:-1]:
                item = item[k]
            item[keys[-1]] = value
            with self.subTest(path=keys), self.assertRaises(ValueError):
                trial.grade_case("pair", changed)
