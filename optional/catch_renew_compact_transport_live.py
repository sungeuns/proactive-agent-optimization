"""Real negotiation and streaming gzip over local TLS. Synthetic public rows only."""

import hashlib
import json
import os
import ssl
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_compact as app
from tools import offerwatch_renew_compact_transport as transport

from . import catch_renew_bulletin_tls as tls


def main():
    assert tls.private()
    with ExitStack() as stack:
        stack.enter_context(tls.bridge(0, None))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(tls.CERT, tls.KEY)
        os.environ["SSL_CERT_FILE"] = tls.CERT

        def accept(server):
            sock, address = server.socket.accept()
            sock.settimeout(4)
            return ctx.wrap_socket(sock, server_side=True), address

        stack.enter_context(patch.object(app.hub.Server, "get_request", accept))
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        moment = int(time.time())
        rows = {
            i: app.wire.Item(
                i,
                f"CL-{i:02}",
                120000,
                95000,
                5000,
                True,
                95000,
                moment - 100,
                moment + 400,
            )
            for i in range(1, 1001)
        }
        output = []
        version = [0]
        failed = [False]

        def get():
            if failed[0]:
                failed[0] = False
                raise OSError("hold")
            return app.api.Page(int(time.time()), rows.copy(), None, False)

        server = stack.enter_context(
            transport.service(directory, get, wait=0.02, heartbeat=2)
        )
        app.wire.connect = tls.route(server.server_address[1])
        clients = {}
        for k in ("whole", "delta", "wholeGzip", "deltaGzip"):
            stream = stack.enter_context(
                app.compressed(tls.SITE, whole=k == "wholeGzip")
                if k.endswith("Gzip")
                else (app.open_stream if k == "delta" else app.board.open_stream)(
                    tls.SITE
                )
            )
            clients[k] = stream
            payload = stream.stream if k.startswith("delta") else stream
            assert isinstance(payload, transport.Reader) == k.endswith("Gzip")
            assert app.board.frame(stream).items == rows

        def trigger():
            version[0] += 1
            (directory / "tick").write_bytes(b"x" * version[0])

        def receive(kind):
            batch = {k: app.board.frame(f) for k, f in clients.items()}
            if kind == "hold":
                assert set(batch.values()) == {"hold"}
                output.append([kind, 4])
                return
            assert all(v.items == rows and v == batch["whole"] for v in batch.values())
            app.wire.fresh(batch["whole"].at, batch["whole"].at, time.time())
            output.append(
                [
                    kind,
                    len(batch),
                    len(rows),
                    hashlib.sha256(app.hub.encode(batch["whole"])).hexdigest(),
                ]
            )

        for k in range(1, 11):
            rows[k] = rows[k]._replace(live=94000, sale=94000)
            trigger()
            receive("edit")
        failed[0] = True
        trigger()
        receive("hold")
        receive("refresh")
        for i in range(1, 1000):
            del rows[i]
        trigger()
        receive("remove")
        rows.clear()
        trigger()
        receive("empty")
        print(json.dumps({"rows": 1000, "first": list(clients), "records": output}))


if __name__ == "__main__":
    main()
