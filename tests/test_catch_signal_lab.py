"""Check TLS accounting, idle hints and independent Sync admissions over loopback."""

import http.client
import shutil
import socket
import ssl
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

from optional import catch_signal_lab as lab
from tools import offerwatch_catch_sync as wire
from tools import offerwatch_catch_sync_client as client

wake = wire.wake
SERIES = "Store"
HEADERS = {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
    "Connection": "keep-alive",
}


@skipUnless(shutil.which("openssl"), "loopback fixture uses openssl")
class Signal(TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home, self.journal = root / "reader", root / "prices"
        self.publish(1)
        self.calls = []

        def checkout(obj):
            self.calls.append(obj)
            return {"total": 99000}

        self.origin = self.enterContext(lab.host(SERIES, self.journal, checkout))
        self.origin.publish(1)
        self.origin.trust(self.home)
        self.addr = (lab.HOST, int(self.origin.origin.rsplit(":", 1)[1]))
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_verify_locations(cadata=self.origin.ca.decode("ascii"))

    def publish(self, n):
        wire.seller.publish(
            SERIES,
            self.journal,
            client.base.sample(1700000000 + n, 4000 if n % 2 else 7000),
        )

    def connect(self):
        conn = http.client.HTTPSConnection(*self.addr, timeout=4, context=self.context)
        self.addCleanup(conn.close)
        return conn

    def sse(self):
        conn = self.connect()
        conn.request("GET", "/events")
        response = conn.getresponse()
        self.addCleanup(response.close)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Content-Type"], "text/event-stream")
        return response

    def event(self, response, n):
        expected = f"id: {n}\ndata: {n}\n\n".encode("ascii")
        self.assertEqual(b"".join(response.readline(64) for _ in range(3)), expected)

    def stats(self, **expected):
        stats = self.origin.stats()
        self.assertEqual(stats["errors"], 0)
        self.assertEqual(stats["overflow"], 0)
        for field, value in expected.items():
            self.assertEqual(stats[field], value, field)
        return stats

    def test_ciphertext_matches_independent_client_socket_count(self):
        # Count both directions at the other endpoint including every handshake byte.
        incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        session = self.context.wrap_bio(incoming, outgoing, server_hostname=lab.HOST)
        sent = received = 0
        with socket.create_connection(self.addr, timeout=4) as sock:

            def drive(fn, *args):
                nonlocal sent, received
                while True:
                    try:
                        return fn(*args)
                    except ssl.SSLWantReadError:
                        pass
                    finally:
                        packet = outgoing.read()
                        if packet:
                            sent += len(packet)
                            sock.sendall(packet)
                    data = sock.recv(65536)
                    self.assertTrue(data)
                    received += len(data)
                    incoming.write(data)

            drive(session.do_handshake)
            message = b"GET /revision HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
            drive(session.write, message)
            reply = b""
            while not reply.endswith(b"\r\n\r\n1\n"):
                data = drive(session.read, 4096)
                self.assertTrue(data)
                reply += data
        self.assertTrue(self.origin.drain())
        counts = self.stats(
            connections=1,
            open=0,
            rx=sent,
            tx=received,
            bytes=sent + received,
            revision=1,
        )
        self.assertGreater(counts["cpu_us"], 0)
        self.assertGreater(sent, len(message))
        self.assertGreater(received, len(reply))

    def test_ten_streams_loss_echo_duplicate_and_reconnect(self):
        streams = [self.sse() for _ in range(10)]
        for stream in streams:
            self.event(stream, 1)
        self.origin.publish(2, "drop")
        self.origin.echo()
        self.origin.publish(3, "double")
        self.origin.publish(4)
        self.origin.pulse()
        for stream in streams:
            for rev in (2, 3, 3, 4, 4):
                self.event(stream, rev)
        self.origin.online(False)
        for stream in streams:
            self.assertEqual(stream.readline(64), b"")
        self.assertTrue(self.origin.drain())
        first = self.stats(
            subscribers=0,
            open=0,
            events=10,
            frames=60,
            dropped=1,
            doubled=1,
            max_subscribers=10,
            pulses=1,
            echoes=1,
            published=4,
        )
        self.origin.publish(5)
        with self.assertRaises(client.FAIL):
            client.sync(self.home, lab=True)
        self.assertTrue(self.origin.drain())
        offline = self.stats(offline=1, sync=0)
        self.assertGreater(offline["rx"], first["rx"])
        self.assertEqual(offline["tx"], first["tx"])
        self.origin.online(True)
        self.event(self.sse(), 5)
        self.assertEqual(client.sync(self.home, lab=True)["lines"], 1)

    def test_warm_revision_sync_and_checkout_share_one_real_connection(self):
        conn = self.connect()
        prior = b""
        for n in (1, 2, 2):
            if n == 2 and prior.count(b"\n") == 1:
                self.publish(2)
                self.origin.publish(2)
            conn.request("GET", "/revision")
            with conn.getresponse() as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), f"{n}\n".encode())
            row = wire.request(SERIES, prior)
            conn.request("POST", wire.ROUTE, wake.encode(row), HEADERS)
            with conn.getresponse() as response:
                self.assertEqual(response.status, 200)
                prior, meta = wire.unpack(prior, row, response.read())
                self.assertEqual(meta["lines"], n)
                self.assertEqual(prior, self.journal.read_bytes())
        for op in ("confirm", "quote"):
            conn.request("POST", "/check", wake.encode({"op": op}), HEADERS)
            with conn.getresponse() as response:
                self.assertEqual(response.headers["Content-Type"], "application/json")
                self.assertEqual(wake.decode(response.read()), {"total": 99000})
        self.assertEqual(self.calls, [{"op": "confirm"}, {"op": "quote"}])
        self.stats(connections=1, sync=3, revision=3, check=2, open=1)
        conn.close()
        self.assertTrue(self.origin.drain())

    def test_overlap_reuses_single_application_and_charges_503(self):
        call = wire.packet
        arrived, release = threading.Event(), threading.Event()

        def slow(*args):
            arrived.set()
            self.assertTrue(release.wait(4))
            return call(*args)

        other = self.home.with_name("second")
        self.origin.trust(other)
        with (
            patch.object(wire, "packet", slow),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            pending = pool.submit(client.sync, self.home, lab=True)
            try:
                self.assertTrue(arrived.wait(3))
                with self.assertRaises(ValueError):
                    client.sync(other, lab=True)
                self.assertFalse((other / client.COPY).exists())
            finally:
                release.set()
            self.assertEqual(pending.result()["status"], "synced")
        self.assertEqual(client.sync(other, lab=True)["status"], "synced")
        self.assertTrue(self.origin.drain())
        self.stats(sync=3, connections=3, peak=2, busy=1, bad=0)

    def test_no_other_routes_or_nonobject_cart_records(self):
        for method, path, body in (
            ("GET", "/events?sku=BOOK", None),
            ("POST", "/check", b"[]"),
            ("POST", "/check", b'{"op":1,"op":2}'),
            ("POST", "/check", b" " * 4097),
            ("GET", "/check", None),
            ("GET", "/prices", None),
        ):
            conn = self.connect()
            conn.request(method, path, body, HEADERS)
            with conn.getresponse() as response:
                self.assertEqual(response.status, 400)
                self.assertEqual(response.read(), b"")
        self.assertEqual(self.calls, [])
        self.assertTrue(self.origin.drain())
        self.stats(bad=6, connections=6)
