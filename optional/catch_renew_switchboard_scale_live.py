"""Actual loopback receivers, synthetic public Bulletin. Launch with the .sh wrapper."""

import asyncio
import http.client
import json
import socket
import sys
import tempfile
import time
from pathlib import Path

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_switchboard_server as sw
from tools.offerwatch_renew_watchlist import require

from .catch_renew_switchboard_scale import METHODS, fingerprints, schedule

LOCAL = "127.0.0.1"
SHARED = "/coalesce"


def elapsed(start):
    return (time.monotonic_ns() - start) // 1000


async def connect(port, path):
    reader, writer = await asyncio.open_connection(
        LOCAL, port, limit=api.MAX_BYTES + 32
    )
    writer.write(
        f"GET {path} HTTP/1.1\r\nHost: {LOCAL}:{port}\r\nConnection: close\r\n\r\n".encode()
    )
    await writer.drain()
    headers = await reader.readuntil(b"\r\n\r\n")
    require(headers.startswith(b"HTTP/1.1 200 ") and b"no-store" in headers)
    return reader, writer, headers


async def get(port, path):
    reader, writer, headers = await connect(port, path)
    try:
        require(b"application/json" in headers)
        return await reader.read(), len(headers)
    finally:
        writer.close()


class Origin:
    """One HTTP store, plus a best-case proxy knowing the exact revision boundary."""

    def __init__(self, folder):
        self.folder = folder
        self.since = int(time.time()) - 3
        self.rows = 1
        self.reads = self.body = self.headers = 0
        self.change(0)

    def change(self, revision):
        self.revision = revision
        self.common = None
        staging = self.folder / "new"
        staging.write_text("1")
        staging.replace(self.folder / "tick")

    def fetch(self):
        return api.download(
            http.client.HTTPConnection(LOCAL, self.port, timeout=4), api.BULLETIN
        )

    async def handle(self, reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            path = request.split(b" ", 2)[1].decode()
            if path == SHARED:
                if self.common is None:
                    self.common = asyncio.create_task(get(self.port, api.BULLETIN))
                data, _ = await self.common
            else:
                require(path == api.BULLETIN)
                price = 95000 - self.revision
                items = [
                    [
                        i,
                        f"S-{i}",
                        120000,
                        price,
                        5000,
                        True,
                        price,
                        self.since,
                        self.since + 480,
                    ]
                    for i in range(1, self.rows + 1)
                ]
                data = json.dumps(
                    {
                        "v": 1,
                        "at": int(time.time()),
                        "items": items,
                        "more": False,
                        "next": None,
                    },
                    separators=(",", ":"),
                ).encode()
                self.reads += 1
                self.body += len(data)
            headers = (
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nCache-Control: no-store\r\n"
                + f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
            )
            if path == api.BULLETIN:
                self.headers += len(headers)
            writer.write(headers + data)
            await writer.drain()
        finally:
            writer.close()


class Receiver:
    def __init__(self):
        self.writer = None

    def close(self):
        if self.writer:
            self.writer.close()
            self.writer = None

    async def receive(self, origin, port, start, path, target):
        frames = []
        size = header_size = 0
        if path == sw.STREAM and not self.writer:
            self.reader, self.writer, headers = await connect(port, path)
            require(b"text/event-stream" in headers)
            header_size = len(headers)
        while True:
            if path == sw.STREAM:
                packet = await self.reader.readuntil(b"\n\n")
                size += len(packet)
                if packet == sw.BEAT:
                    continue
                require(packet.startswith(b"data: "))
                data = packet[6:-2]
            else:
                data, header_size = await get(port, path)
                size += len(data)
            page = api.parse(data, api.BULLETIN)
            item = page.items[1]
            require(
                len(page.items) == origin.rows
                and item.sku == "S-1"
                and item.stock
                and item.start == origin.since
                and item.end == origin.since + 480
                and time.time() < item.end
            )
            revision = 95000 - item.live
            frames.append(revision)
            if revision == target:
                return elapsed(start), size, frames, header_size
            require(path == sw.STREAM and revision < target)


async def collect(clients, origin, port, start, path=sw.STREAM, target=None):
    if target is None:
        target = origin.revision
    received = await asyncio.wait_for(
        asyncio.gather(
            *(c.receive(origin, port, start, path, target) for c in clients)
        ),
        timeout=8,
    )
    return {
        "us": [r[0] for r in received],
        "received_bytes": sum(r[1] for r in received),
        "received_headers": sum(r[3] for r in received),
        "frames": [r[2] for r in received],
    }


async def arm(origin, method, count):
    clients = [Receiver() for _ in range(count)]
    path = {"direct": api.BULLETIN, "shared": SHARED}.get(method, sw.STREAM)
    phases = []
    with sw.service(origin.folder, origin.fetch, wait=METHODS[method]) as server:
        port = server.server_address[1] if path == sw.STREAM else origin.port
        try:
            for revision in range(7):
                n, size, headers = origin.reads, origin.body, origin.headers
                start = time.monotonic_ns()
                origin.change(revision)
                phase = await collect(clients, origin, port, start, path)
                phases.append(
                    dict(
                        reads=origin.reads - n,
                        origin_bytes=origin.body - size,
                        origin_headers=origin.headers - headers,
                        **phase,
                    )
                )
        finally:
            for client in clients:
                client.close()
    return {"method": method, "count": count, "phases": phases}


async def interruption(origin, server):
    port = server.server_address[1]
    clients = [Receiver() for _ in range(8)]
    try:
        origin.change(0)
        await collect(clients, origin, port, time.monotonic_ns())
        clients[-1].close()
        origin.change(1)
        offline = await collect(clients[:-1], origin, port, time.monotonic_ns())
        joined = await collect(clients[-1:], origin, port, time.monotonic_ns())
        n = origin.reads
        start = time.monotonic_ns()
        listening = asyncio.create_task(
            collect(clients, origin, port, start, target=21)
        )
        for i in range(2, 22):
            origin.change(i)
            if i < 21:
                await asyncio.sleep(0.005)
        last = elapsed(start)
        burst = await listening
        return {
            "offline": offline,
            "joined": joined,
            "burst": burst,
            "span_us": last,
            "burst_reads": origin.reads - n,
        }
    finally:
        for client in clients:
            client.close()


async def slow(origin, server):
    port = server.server_address[1]
    clients = [Receiver() for _ in range(8)]
    # Never read this connection. Let the OS acknowledge only up to its small buffer.
    with socket.socket() as stalled:
        stalled.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        stalled.connect((LOCAL, port))
        stalled.sendall(
            f"GET {sw.STREAM} HTTP/1.1\r\nHost: {LOCAL}:{port}\r\n\r\n".encode()
        )
        origin.rows = 1000
        try:
            rounds = []
            for i in range(65):
                start = time.monotonic_ns()
                origin.change(i)
                phase = await collect(clients, origin, port, start)
                with server.fanout.lock:
                    rounds.append(dict(connected=len(server.fanout.clients), **phase))
            return rounds
        finally:
            for client in clients:
                client.close()


async def main():
    require(
        Path.cwd() == Path("/lab") and [n for _, n in socket.if_nameindex()] == ["lo"]
    )
    with tempfile.TemporaryDirectory() as folder:
        origin = Origin(Path(folder))
        async with await asyncio.start_server(
            origin.handle, LOCAL, 0, backlog=300
        ) as store:
            origin.port = store.sockets[0].getsockname()[1]
            trials = [await arm(origin, method, n) for method, n in schedule()]
            with sw.service(folder, origin.fetch) as server:
                reconnect = await interruption(origin, server)
            with sw.service(folder, origin.fetch) as server:
                blocked = await slow(origin, server)
            print(
                json.dumps(
                    {
                        "dataset": "synthetic-loopback-v1",
                        "python": sys.version.split()[0],
                        "source": fingerprints(),
                        "trials": trials,
                        "reconnect": reconnect,
                        "blocked": blocked,
                    },
                    separators=(",", ":"),
                )
            )


if __name__ == "__main__":
    asyncio.run(main())
