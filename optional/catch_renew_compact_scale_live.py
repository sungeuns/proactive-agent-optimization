"""Measure serialized HTTP traffic across three loopback links in a private netns."""

import asyncio
import http.client
import io
import json
import socket
import sys
import tempfile
import time
import zlib
from pathlib import Path

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_compact_codec as codec
from tools import offerwatch_renew_compact_server as board
from tools import offerwatch_renew_switchboard as client
from tools import offerwatch_renew_switchboard_server as sw
from tools.offerwatch_renew_watchlist import fresh, require

from . import catch_renew_compact_scale_model as model

LOCAL = "127.0.0.1"


def elapsed(start):
    return (time.monotonic_ns() - start) // 1000


async def connect(port, path):
    r, w = await asyncio.open_connection(LOCAL, port, limit=api.MAX_BYTES + 64)
    w.write(
        f"GET {path} HTTP/1.1\r\nHost: {LOCAL}:{port}\r\nConnection: close\r\n\r\n".encode()
    )
    await w.drain()
    h = await r.readuntil(b"\r\n\r\n")
    require(h.startswith(b"HTTP/1.1 200 ") and b"no-store" in h)
    return r, w, h


class Origin:
    def __init__(self, folder):
        self.folder = folder
        self.logs = []
        self.since = int(time.time()) - 5
        self.prices = []

    def tick(self):
        tmp = self.folder / "new"
        tmp.write_text("new")
        tmp.replace(self.folder / "tick")

    def fetch(self):
        return api.download(
            http.client.HTTPConnection(LOCAL, self.port, timeout=5), api.BULLETIN
        )

    async def handle(self, reader, writer):
        try:
            req = await reader.readuntil(b"\r\n\r\n")
            require(req.split(b" ")[1] == api.BULLETIN.encode())
            at = int(time.time())
            body = model.payload(model.catalog(self.prices, self.since, at))
            packet = model.response(body)
            self.logs.append([at, len(body), len(packet)])
            writer.write(packet)
            await writer.drain()
        finally:
            writer.close()


class Relay:
    """Equal HTTP chunk framing. No speculative buffers or delayed gzip flushes."""

    def __init__(self, port):
        self.port = port
        self.upstream_headers = []

    async def handle(self, reader, writer):
        upstream = None
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            method = request.split(b" ")[1][1:].decode()
            require(method in model.METHODS)
            path = codec.PATH if method.startswith("compact") else sw.STREAM
            r, upstream, h = await connect(self.port, path)
            require(b"text/event-stream" in h)
            self.upstream_headers.append(len(h))
            gzip = method.endswith(".gz")
            compressor = zlib.compressobj(6, wbits=31) if gzip else None
            writer.write(model.header(gzip))
            await writer.drain()
            while not reader.at_eof():
                packet = await r.readuntil(b"\n\n")
                if gzip:
                    packet = compressor.compress(packet) + compressor.flush(
                        zlib.Z_SYNC_FLUSH
                    )
                writer.write(f"{len(packet):x}\r\n".encode() + packet + b"\r\n")
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            return
        finally:
            writer.close()
            if upstream:
                upstream.close()


class Reader:
    def __init__(self, key, index, port):
        self.key, self.index, self.port = key, index, port
        self.writer = None
        self.gzip = key.endswith(".gz")
        self.compact = key.startswith("compact")

    def close(self):
        if self.writer:
            self.writer.close()
            self.writer = None

    async def read(self, origin, start, stage):
        headers = 0
        if self.writer is None:
            self.reader, self.writer, h = await connect(self.port, "/" + self.key)
            require(h == model.header(self.gzip))
            headers = len(h)
            self.inflate = zlib.decompressobj(wbits=31) if self.gzip else None
            self.decoder = codec.Decoder()
        line = await self.reader.readline()
        size = int(line, 16)
        require(0 < size <= api.MAX_BYTES + 8)
        packed = await self.reader.readexactly(size)
        require(await self.reader.readexactly(2) == b"\r\n")
        wall = time.time_ns() // 1000
        cpu = time.thread_time_ns()
        packet = self.inflate.decompress(packed) if self.gzip else packed
        broken = stage == "next" and self.index == 0 and self.compact
        skip = stage == "drop" and self.index == 0
        if not skip:
            try:
                page = (
                    self.decoder.packet(packet)
                    if self.compact
                    else client.frame(io.BytesIO(packet))
                )
            except ValueError:
                if not broken:
                    raise
                page = "gap"
                require(self.decoder.failed)
                self.close()
            else:
                require(not broken)
        else:
            page = "skip"
        cost = time.thread_time_ns() - cpu
        lag = elapsed(start)
        if stage == "idle":
            require(page == "beat" and packet == sw.BEAT)
            seq = at = 0
            kind = "beat"
        else:
            body = json.loads(packet[6:-2])
            if self.compact:
                tag, seq, at = body[:3]
                kind = "delta" if tag == 2 else "snapshot"
            else:
                seq, at = 0, body["at"]
                kind = "full"
            if not (skip or broken):
                fresh(at, at, time.time())
                require(page == model.catalog(origin.prices, origin.since, at))
        return {
            "method": self.key,
            "index": self.index,
            "kind": kind,
            "seq": seq,
            "at": at,
            "status": "dropped"
            if skip
            else "gap"
            if broken
            else "beat"
            if stage == "idle"
            else "matched",
            "raw": len(packet),
            "crc": zlib.crc32(packet),
            "body": size,
            "response": headers + len(line) + size + 2,
            "header": headers,
            "wallUs": wall,
            "decodeNs": cost,
            "lagUs": lag,
        }


async def trial(origin, size, reverse):
    with board.service(origin.folder, origin.fetch) as server:
        relay = Relay(server.server_address[1])
        async with await asyncio.start_server(
            relay.handle, LOCAL, 0, backlog=100
        ) as proxy:
            port = proxy.sockets[0].getsockname()[1]
            clients = [Reader(key, i, port) for key, i in model.readers(reverse)]
            records = []
            try:
                for revision, stage in enumerate(model.plan(size)):
                    origin.prices = model.advance(size, stage, origin.prices, revision)
                    origin.logs.clear()
                    relay.upstream_headers.clear()
                    if stage == "away":
                        for c in clients:
                            if c.index == 0:
                                c.close()
                    active = [
                        c for c in clients if model.audience(c.key, stage, c.index)
                    ]
                    start = time.monotonic_ns()
                    fallback = []
                    if stage == "repair":
                        # Match the immediate full-store check used by the agent on gaps.
                        async def check(start=start):
                            reader, writer, h = await connect(origin.port, api.BULLETIN)
                            try:
                                blob = await reader.read()
                                page = api.parse(blob, api.BULLETIN)
                                fresh(page.at, page.at, time.time())
                                require(
                                    page
                                    == model.catalog(
                                        origin.prices, origin.since, page.at
                                    )
                                )
                                return [len(h) + len(blob), elapsed(start)]
                            finally:
                                writer.close()

                        fallback = await asyncio.gather(*(check() for _ in active))
                    elif stage not in ("initial", "idle", "return"):
                        origin.tick()
                    packets = await asyncio.wait_for(
                        asyncio.gather(*(c.read(origin, start, stage) for c in active)),
                        timeout=9,
                    )
                    records.append(
                        {
                            "stage": stage,
                            "origin": origin.logs.copy(),
                            "hubHeaders": relay.upstream_headers.copy(),
                            "direct": fallback,
                            "clients": packets,
                        }
                    )
            finally:
                for c in clients:
                    c.close()
            return {"rows": size, "reverse": reverse, "steps": records}


async def main():
    require(
        Path.cwd() == Path("/lab") and [n for _, n in socket.if_nameindex()] == ["lo"]
    )
    with tempfile.TemporaryDirectory() as folder:
        origin = Origin(Path(folder))
        async with await asyncio.start_server(origin.handle, LOCAL, 0) as store:
            origin.port = store.sockets[0].getsockname()[1]
            trials = []
            for reverse in (False, True):
                for size in model.SIZES:
                    trials.append(await trial(origin, size, reverse))
                    print(size, reverse, file=sys.stderr, flush=True)
            print(
                json.dumps(
                    {
                        "dataset": "compact-http-gzip-v1",
                        "source": model.fingerprints(),
                        "python": sys.version.split()[0],
                        "zlib": zlib.ZLIB_RUNTIME_VERSION,
                        "since": origin.since,
                        "trials": trials,
                    },
                    separators=(",", ":"),
                )
            )


if __name__ == "__main__":
    asyncio.run(main())
