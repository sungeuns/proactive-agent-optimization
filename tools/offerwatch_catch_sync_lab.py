"""Temporary HTTPS loopback only. No persistent key or external host."""

import os
import ssl
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

from tools import offerwatch_catch_sync as wire

wake = wire.wake


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass

    def get_environ(self):
        env = super().get_environ()
        env["HTTPS"] = "on"
        return env


class Station:
    def __init__(self, series, port, ca):
        self.series = series
        self.origin = f"https://127.0.0.1:{port}"
        self.ca = ca

    def trust(self, directory):
        home = Path(directory)
        home.mkdir(mode=0o700, exist_ok=True)
        config = wake.encode(
            {
                "origin": self.origin,
                "series": self.series,
                "profile": wire.seller.PROFILE,
            }
        )
        for name, raw in (("trust.json", config), ("ca.pem", self.ca)):
            with (home / name).open("xb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(raw)


@contextmanager
def host(series, public_path, *, app=None):
    """Serve a single source in the current process, with a fresh one-day certificate."""
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = Path(tmp) / "loop.pem", Path(tmp) / "key.pem"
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
            check=True,
            capture_output=True,
            timeout=15,
        )
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        if app is None:
            app = wire.application(series, public_path)
        with make_server("127.0.0.1", 0, app, handler_class=Quiet) as http:
            http.socket = ctx.wrap_socket(http.socket, server_side=True)
            server = threading.Thread(
                target=http.serve_forever, args=(0.03,), daemon=True
            )
            server.start()
            try:
                yield Station(series, http.server_port, cert.read_bytes())
            finally:
                http.shutdown()
                server.join()


def demo():
    """Replay three old observations through independent devices. No private claims."""
    from tools import offerwatch_catch_sync_client as client

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        journal = root / "prices"
        first, second = root / "first", root / "second"
        series = "Store"
        with host(series, journal) as service:
            for folder in (first, second):
                service.trust(folder)
            receipts = []
            for i, fee in enumerate((4000, 7000, 4000)):
                wire.seller.publish(
                    series, journal, client.base.sample(1700000000 + i, fee)
                )
                if not i:
                    receipts.append(client.sync(first, lab=True))
            for folder in (first, first, second):
                receipts.append(client.sync(folder, lab=True))
                wake.need((folder / client.COPY).read_bytes() == journal.read_bytes())
            return {
                "status": "demo",
                "synthetic": True,
                "devices": 2,
                "displayed": False,
                "lines": [item["lines"] for item in receipts],
                "reads": [item["status"] for item in receipts],
                "received_bytes": [item["received_bytes"] for item in receipts],
                "end": receipts[-1]["end"],
                "sha256": receipts[-1]["sha256"],
            }
