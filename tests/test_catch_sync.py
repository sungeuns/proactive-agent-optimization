"""Source custody, restart and delivery boundaries for the opt-in HTTPS pilot."""

import gzip
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

from optional.catch_kit import source_app, sync_app
from tools import offerwatch_catch_sync as wire
from tools import offerwatch_catch_sync_client as client
from tools import offerwatch_catch_sync_lab as lab

seller, wake, base = wire.seller, wire.wake, client.base
AT = 1700000000
SERIES = "Store"


class Fixture(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "journal"
        self.home = self.root / "agent"
        self.copy = self.home / client.COPY
        self.config = self.home / "trust.json"
        self.marker = self.home / client.BINDING
        self.post(0)
        self.first = self.path.read_bytes()
        self.row = wire.request(SERIES, b"")
        self.body = self.packet(self.row)

    def post(self, i):
        seller.publish(SERIES, self.path, base.sample(AT + i, 7000 if i % 2 else 4000))

    def packet(self, row):
        return wire.packet(SERIES, self.path, wake.encode(row))


class Protocol(Fixture):
    def test_start_resume_and_empty_member(self):
        self.assertEqual(wire.unpack(b"", self.row, self.body)[0], self.first)
        prior = self.first
        for i in (1, 2):
            self.post(i)
        for expected in ("suffix", "unchanged"):
            row = wire.request(SERIES, prior)
            raw = self.packet(row)
            suffix = gzip.decompress(raw.split(b"\n", 1)[1])
            self.assertEqual(bool(suffix), expected == "suffix")
            whole, meta = wire.unpack(prior, row, raw)
            self.assertEqual(meta["end"], AT + 2)
            self.assertEqual(prior + suffix, whole)
            self.assertEqual(whole, self.path.read_bytes())
            prior = whole

    def test_unauthorized_extensions_and_bad_cursors(self):
        for delta in [
            {"nonce": "ab"},
            {"prefix": "1" * 64},
            {"series": "Other"},
            {"version": "v0"},
            {"profile": "other"},
            {"sku": "BOOK"},
            {"cap": 100000},
            {"offset": False},
            {"offset": 1, "prefix": seller.stamp(self.first[:1])},
            {"offset": -1},
            {"offset": len(self.first) + 1},
        ]:
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.packet(self.row | delta)
        for raw in (
            wake.encode(self.row) + b" ",
            b"{",
            b"x" * 513,
            b'{"series":"a","series":"a"}',
        ):
            with self.assertRaises(ValueError):
                wire.packet(SERIES, self.path, raw)

    def test_replay_gzip_crc_truncation_bomb_and_future(self):
        header, stream = self.body.split(b"\n", 1)
        meta = wake.decode(header)
        for bad in [
            b"",
            header,
            header + b"\n",
            self.body[:-1],
            self.body + b"x",
            self.body + gzip.compress(b""),
            self.body[:-1] + bytes([self.body[-1] ^ 1]),
            header + b"\n" + gzip.compress(b"a" * 1_000_000),
            b" " * 1024 + self.body,
            *[
                wake.encode(meta | delta) + b"\n" + stream
                for delta in (
                    {"size": seller.MAX_FILE + 1},
                    {"end": AT + 1},
                    {"size": len(self.first) + 1},
                    {"size": True},
                    {"offset": False},
                    {"request": 1},
                    {"nonce": "1" * 32},
                    {"sha256": "1" * 64},
                    {"series": "Wrong"},
                )
            ],
        ]:
            with self.assertRaises(client.FAIL):
                wire.unpack(b"", self.row, bad)
        with self.assertRaises(ValueError):
            wire.unpack(b"", wire.request(SERIES, b""), self.body)
        with patch.object(wake, "millis", return_value=AT * 1000 - 1):
            with self.assertRaises(ValueError):
                wire.unpack(b"", self.row, self.body)
            with self.assertRaises(ValueError):
                self.packet(self.row)

    def test_corrupt_history_even_when_header_matches(self):
        for data in (
            self.first * 2,
            self.first + b"\n",
            self.first.replace(b"Store", b"Other"),
        ):
            head = wake.decode(self.body.split(b"\n")[0])
            head.update(size=len(data), sha256=seller.stamp(data))
            with self.assertRaises(ValueError):
                wire.unpack(
                    b"", self.row, wake.encode(head) + b"\n" + gzip.compress(data)
                )
        self.path.write_bytes(self.first * 2)
        with self.assertRaises(ValueError):
            self.packet(self.row)

    def invoke(self, app, **kwargs):
        msg = wake.encode(self.row)
        env = {
            "wsgi.url_scheme": "https",
            "wsgi.input": io.BytesIO(msg),
            "REQUEST_METHOD": "POST",
            "CONTENT_TYPE": "application/json",
            "HTTP_CACHE_CONTROL": "no-store",
            "CONTENT_LENGTH": str(len(msg)),
            "PATH_INFO": wire.ROUTE,
        }
        result = []
        body = b"".join(
            app(env | kwargs, lambda status, h: result.append((status, dict(h))))
        )
        status, headers = result[0]
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["Content-Length"], str(len(body)))
        return status[:3], body

    def test_restrict_route_headers_and_credentials(self):
        app = wire.application(SERIES, self.path)
        self.assertEqual(self.invoke(app)[0], "200")
        for invalid in (
            {"wsgi.url_scheme": "http"},
            {"SCRIPT_NAME": "/root"},
            {"HTTP_COOKIE": "x"},
            {"HTTP_AUTHORIZATION": "x"},
            {"HTTP_CONTENT_ENCODING": "gzip"},
            {"QUERY_STRING": "x=y"},
            {"HTTP_TRANSFER_ENCODING": "chunked"},
            {"REQUEST_METHOD": "GET"},
            {"CONTENT_LENGTH": "513"},
            {"CONTENT_LENGTH": "-1"},
            {"HTTP_CACHE_CONTROL": "public"},
            {"PATH_INFO": "/.journal.origin"},
            {"CONTENT_TYPE": "text/plain"},
            {"CONTENT_LENGTH": "511"},
        ):
            self.assertEqual(self.invoke(app, **invalid), ("400", b""))

    def test_busy_handler_returns_empty_and_recovers(self):
        app = wire.application(SERIES, self.path)
        called = []
        original = wire.packet

        def nested(*args):
            called.append(self.invoke(app))
            return original(*args)

        with patch.object(wire, "packet", nested):
            self.assertEqual(self.invoke(app)[0], "200")
        self.assertEqual(called, [("503", b"")])
        self.assertEqual(self.invoke(app)[0], "200")


class Custody(Fixture):
    def setUp(self):
        super().setUp()
        self.home.mkdir(mode=0o700)
        self.conf = {
            "origin": "https://shop.example",
            "series": SERIES,
            "profile": seller.PROFILE,
        }
        self.config.write_bytes(wake.encode(self.conf))
        self.config.chmod(0o600)
        exchange = patch.object(client, "exchange", side_effect=self.reply)
        self.transport = exchange.start()
        self.addCleanup(exchange.stop)

    def reply(self, host, port, ca, message, start):
        return wire.packet(SERIES, self.path, message)

    def poll(self):
        return client.sync(self.home)

    def test_unbound_and_unsafe_config(self):
        for origin in (
            "http://shop.example",
            "https://127.0.0.1:4040",
            "https://a.local/",
            "https://name@shop.test",
            "https://shop.test:444",
            "https://shop.EXAMPLE",
            "https://shop.test?item=1",
            "https://localhost",
            "https://192.0.2.2",
            "https://shop.test\n",
        ):
            self.config.write_bytes(wake.encode(self.conf | {"origin": origin}))
            with self.assertRaises(ValueError):
                self.poll()
        self.config.write_bytes(wake.encode(self.conf))
        self.home.chmod(0o750)
        with self.assertRaises(ValueError):
            self.poll()
        self.home.chmod(0o700)
        self.config.chmod(0o644)
        with self.assertRaises(ValueError):
            self.poll()
        self.config.chmod(0o600)
        self.copy.symlink_to(self.path)
        with self.assertRaises(ValueError):
            self.poll()
        self.copy.unlink()
        self.copy.write_bytes(self.first)
        self.copy.chmod(0o600)
        with self.assertRaises(ValueError):
            self.poll()
        self.transport.assert_not_called()

    def test_configuration_and_loss(self):
        self.poll()
        for change in (
            {"origin": "https://other.example"},
            {"profile": "other"},
            {"series": "Other"},
        ):
            self.config.write_bytes(wake.encode(self.conf | change))
            with self.assertRaises(ValueError):
                self.poll()
        self.config.write_bytes(wake.encode(self.conf))
        self.copy.write_bytes(self.first + b"\n")
        with self.assertRaises(ValueError):
            self.poll()
        self.copy.unlink()
        with self.assertRaises(ValueError):
            self.poll()
        self.transport.assert_called_once()

    def test_racing_trust_edit_and_exclusive_lock(self):
        self.poll()
        self.post(1)

        def swap(*args):
            with self.assertRaises(BlockingIOError):
                self.poll()
            self.config.write_bytes(
                wake.encode(self.conf | {"origin": "https://other.example"})
            )
            return self.reply(*args)

        self.transport.side_effect = swap
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.first, self.copy.read_bytes())

    def test_mutated_and_rewound_store(self):
        self.poll()
        self.post(1)
        self.poll()
        old = self.copy.read_bytes()
        for invalid in (self.first, old.replace(b"99000", b"98000")):
            self.path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                self.poll()
            self.assertEqual(old, self.copy.read_bytes())

    def test_missed_intent_before_replacement_and_newer_revision(self):
        self.poll()
        self.post(1)
        original = os.replace

        def fail(src, dst):
            if dst == self.copy:
                raise OSError
            return original(src, dst)

        with patch.object(os, "replace", fail), self.assertRaises(OSError):
            self.poll()
        self.assertEqual(self.first, self.copy.read_bytes())
        self.post(2)
        self.assertEqual(self.poll()["lines"], 3)
        self.assertEqual(self.path.read_bytes(), self.copy.read_bytes())

    def test_cold_and_warm_crash_at_each_fsync(self):
        self.post(1)
        both = self.path.read_bytes()
        for warm in (False, True):
            for stop in range(1, 7 if warm else 9):
                with self.subTest(warm=warm, stop=stop):
                    for file in (self.copy, self.marker):
                        file.unlink(missing_ok=True)
                    if warm:
                        self.path.write_bytes(self.first)
                        self.poll()
                        self.path.write_bytes(both)
                    n = 0
                    real = os.fsync

                    def fail(fd, stop=stop, real=real):
                        nonlocal n
                        n += 1
                        if n == stop:
                            raise OSError
                        real(fd)

                    with patch.object(os, "fsync", fail), self.assertRaises(OSError):
                        self.poll()
                    self.assertIn(
                        seller.existing(self.copy), (self.first if warm else b"", both)
                    )
                    self.assertEqual(self.poll()["sha256"], seller.stamp(both))
                    self.assertEqual(self.copy.read_bytes(), both)
                    self.assertEqual(self.poll()["status"], "unchanged")

    def test_timeout_after_staging_and_after_replacement(self):
        self.poll()
        self.post(1)
        real = os.fsync
        for tick in (3, 4):
            elapsed = [0]
            count = [0]

            def slow(fd, when=tick, count=count, elapsed=elapsed):
                real(fd)
                count[0] += 1
                if count[0] == when:
                    elapsed[0] = 3

            with (
                patch.object(os, "fsync", slow),
                patch.object(
                    client.time, "monotonic", lambda elapsed=elapsed: elapsed[0]
                ),
                self.assertRaises(ValueError),
            ):
                self.poll()
            self.assertEqual(
                self.copy.read_bytes(),
                self.first if tick == 3 else self.path.read_bytes(),
            )
            if tick == 3:
                client_fd = os.open(self.home, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    client.pin(
                        client_fd,
                        self.home,
                        client.settings(self.home, False)[0],
                        self.first,
                    )
                finally:
                    os.close(client_fd)
        self.assertEqual(self.poll()["status"], "unchanged")

    def test_unchanged_is_not_permission(self):
        db = self.root / "private.db"
        user = {
            "series": SERIES,
            "sku": "BOOK",
            "cap": 100000,
            "stop": wake.millis() // 1000 + 120,
        }
        wake.device.handle(db, ["arm", wake.millis()], user)
        self.poll()
        at = self.copy.stat()
        self.assertEqual(self.poll()["status"], "unchanged")
        self.assertTrue(os.path.samestat(at, self.copy.stat()))
        wake.device.handle(db, ["withdraw"])
        self.post(1)
        self.post(2)
        self.assertEqual(self.poll()["lines"], 3)
        self.assertEqual(
            wake.device.handle(db, ["status", wake.millis()])["status"], "withdrawn"
        )


@skipUnless(shutil.which("openssl"), "loopback fixture uses openssl")
class HTTPS(Fixture):
    def run_app(self, file, *args, raw=b"", status=0):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", file, *args],
            check=False,
            input=raw,
            capture_output=True,
            cwd=self.root,
            timeout=20,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertEqual((result.stdout, result.stderr), (b"", b"hold\n"))
        else:
            return wake.decode(result.stdout)

    def test_restart_with_unmodified_offline_commands_in_between(self):
        original = self.root / "source.pyz"
        original.write_bytes(source_app())
        self.assertEqual(
            seller.stamp(original.read_bytes()),
            "adb1e743a79e876c2004e282d0c32614544297180a3d615b1e0a5db33222fc95",
        )
        app = self.root / "sync.pyz"
        app.write_bytes(sync_app())
        with lab.host(SERIES, self.path) as service:
            service.trust(self.home)
            self.run_app(app, "sync", self.home, status=2)
            self.assertEqual(self.run_app(app, "sync-lab", self.home)["lines"], 1)
            self.post(1)
            both = self.path.read_bytes()
            self.run_app(
                original,
                "mirror",
                SERIES,
                self.copy,
                seller.stamp(both),
                raw=both,
                status=2,
            )
            self.run_app(
                original,
                "feed",
                SERIES,
                self.copy,
                raw=base.sample(AT + 1, 7000),
                status=2,
            )
            self.assertEqual(self.first, self.copy.read_bytes())
            self.assertEqual(self.run_app(app, "sync-lab", self.home)["lines"], 2)
            self.assertEqual(self.copy.read_bytes(), both)
            self.assertEqual(
                self.run_app(app, "sync-lab", self.home)["status"], "unchanged"
            )
            self.assertEqual(
                self.run_app(app, "inspect", raw=base.sample(AT, 4000))["units"], 2
            )

    def test_lab_trust_and_wrong_root(self):
        with (
            lab.host(SERIES, self.path) as service,
            lab.host(SERIES, self.path) as wrong,
        ):
            service.trust(self.home)
            ca = self.home / "ca.pem"
            ca.write_bytes(wrong.ca)
            with self.assertRaises(client.ssl.SSLCertVerificationError):
                client.sync(self.home, lab=True)
            self.assertFalse(self.copy.exists())
            ca.write_bytes(service.ca)
            with self.assertRaises(ValueError):
                client.sync(self.home, lab=True)

    def test_real_tls_rejects_malformed_http(self):
        actual = wire.application(SERIES, self.path)
        state = []

        def app(env, start):
            if not state:
                return actual(env, start)
            status, headers, body = state
            start(status, headers)
            return [body]

        normal = [
            ("Content-Type", "application/octet-stream"),
            ("Cache-Control", "no-store"),
        ]
        length = ("Content-Length", str(len(self.body)))
        with lab.host(SERIES, self.path, app=app) as service:
            service.trust(self.home)
            client.sync(self.home, lab=True)
            for status, fields, body in [
                ("302 Found", [("Location", "/offerwatch/v1/sync")], b""),
                ("503 Service Unavailable", [], b""),
                ("200 OK", [length, length], self.body),
                ("200 OK", [length], self.body[:9]),
                ("200 OK", [length], self.body),
                ("200 OK", [length, ("Content-Encoding", "gzip")], self.body),
                ("200 OK", [("Content-Length", str(wire.BOUND + 1))], b""),
                ("200 OK", [length, ("Cache-Control", "private")], self.body),
            ]:
                state[:] = [status, [*normal, *fields], body]
                with self.assertRaises(client.FAIL):
                    client.sync(self.home, lab=True)
                self.assertEqual(self.copy.read_bytes(), self.first)

    def test_standalone_demo(self):
        app = self.root / "sync.pyz"
        app.write_bytes(sync_app())
        row = self.run_app(app, "sync-demo")
        self.assertEqual(row["lines"], [1, 3, 3, 3])
        self.assertEqual(row["reads"], ["synced", "synced", "unchanged", "synced"])
        self.assertFalse(row["displayed"])
        self.assertEqual(row["end"], AT + 2)
