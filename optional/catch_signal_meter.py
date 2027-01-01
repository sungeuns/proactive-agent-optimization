"""Measure disconnected TLS exchanges in memory, with no sockets or app framing."""

import ssl
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

HOST = "127.0.0.1"
LIMIT = 16 * 1024


class Contexts(NamedTuple):
    client: ssl.SSLContext
    server: ssl.SSLContext


@contextmanager
def contexts():
    """Use the Signal lab's temporary identity and client trust policy."""
    with tempfile.TemporaryDirectory() as folder:
        cert, key = Path(folder) / "lab.pem", Path(folder) / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-nodes",
                "-newkey",
                "rsa:2048",
                "-keyout",
                key,
                "-out",
                cert,
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-addext",
                "basicConstraints=critical,CA:FALSE",
                "-addext",
                "keyUsage=critical,digitalSignature,keyEncipherment",
                "-addext",
                "extendedKeyUsage=serverAuth",
            ],
            capture_output=True,
            check=True,
            timeout=15,
        )
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(cert, key)
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.hostname_checks_common_name = False
        client.load_verify_locations(cadata=cert.read_text("ascii"))
    yield Contexts(client, server)


def _check(ok):
    if not ok:
        raise ValueError("Incomplete TLS measurement")


class _Endpoint:
    def __init__(self, ctx, server):
        self.incoming = ssl.MemoryBIO()
        self.outgoing = ssl.MemoryBIO()
        self.tls = ctx.wrap_bio(
            self.incoming,
            self.outgoing,
            server_side=server,
            server_hostname=None if server else HOST,
        )

    def transfer(self, peer):
        data = self.outgoing.read()
        if data:
            _check(peer.incoming.write(data) == len(data))
        return len(data)


def failed_hello(ctx):
    """Count only what a new client sends before receiving any response."""
    client = _Endpoint(ctx.client, False)
    try:
        client.tls.do_handshake()
    except ssl.SSLWantReadError:
        size = len(client.outgoing.read())
        _check(size > 0)
        return size
    raise ValueError("Expected a server response")


class Channel:
    """One serial, fully authenticated connection, counted from the seller's side.

    rx is client to merchant, tx is merchant to client. A dropped connection
    pays only for bytes already transferred. Call close for an orderly ending.
    """

    def __init__(self, ctx):
        self.client = _Endpoint(ctx.client, False)
        self.server = _Endpoint(ctx.server, True)
        self.rx = self.tx = 0
        self.closed = False
        self._exchange("do_handshake")
        self._drain()

    def _flush(self):
        self.rx += self.client.transfer(self.server)
        self.tx += self.server.transfer(self.client)

    def _exchange(self, operation):
        remaining = [self.client, self.server]
        for _ in range(16):
            for endpoint in remaining.copy():
                try:
                    getattr(endpoint.tls, operation)()
                except ssl.SSLWantReadError:
                    pass
                else:
                    remaining.remove(endpoint)
                self._flush()
            if not remaining:
                return
        raise ValueError("Incomplete TLS exchange")

    def _drain(self):
        # Process post-handshake records, including any session tickets, before
        # a caller takes a byte reading. No application data may be left over.
        for _ in range(16):
            self._flush()
            pending = []
            for endpoint in (self.client, self.server):
                _check(endpoint.tls.pending() == 0)
                if endpoint.incoming.pending:
                    pending.append(endpoint)
            if not pending:
                return
            for endpoint in pending:
                try:
                    endpoint.tls.read(1)
                except ssl.SSLWantReadError:
                    continue
                raise ValueError("Unexpected application data or early closure")
        raise ValueError("Incomplete TLS drain")

    def send(self, to_merchant: bool, payload: bytes) -> bytes:
        """Write one caller-supplied frame and verify exactly what the peer read."""
        _check(not self.closed and type(to_merchant) is bool)
        _check(type(payload) is bytes and 0 < len(payload) <= LIMIT)
        sender, receiver = self.client, self.server
        if not to_merchant:
            sender, receiver = receiver, sender
        _check(sender.tls.write(payload) == len(payload))
        self._flush()
        received = bytearray()
        while len(received) < len(payload):
            piece = receiver.tls.read(len(payload) - len(received))
            _check(piece)
            received.extend(piece)
        _check(received == payload)
        self._drain()
        return bytes(received)

    def close(self):
        if not self.closed:
            self.closed = True
            self._exchange("unwrap")
            _check(
                not self.client.incoming.pending and not self.server.incoming.pending
            )
