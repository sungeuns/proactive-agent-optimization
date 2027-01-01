"""Loopback-only HTTP publisher, real MCP subscriptions, reconnect and lost mirror."""

import asyncio
import contextlib
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
from email.utils import formatdate
from importlib.metadata import version
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from optional import catch_renew_roster_python_live as sdk

need = sdk.need
APP = ROOT / "artifacts/OfferWatch-CartChecks.pyz"
PLAN = ROOT / "research/catch-renew-crossing-host-plan.ko.md"
MODES = ("current", "partial-tag", "whole-tag", "always")
HOST = "127.0.0.1"
now = sdk.now


def digest(data):
    return hashlib.sha256(data).hexdigest()


def table(base, stage, latest=False):
    lines = [sdk.HEADER]
    for c in "ABCDEF":
        for i in range(16):
            for v in (
                [2, 3]
                if stage == "full" and not latest
                else [{"anchor": 1, "high": 2, "gap": 3, "full": 3}[stage]]
            ):
                extra = (
                    (v == 1 and c == "B")
                    or (v == 2 and c in "ACF")
                    or (v == 3 and c == "D")
                )
                unit = 95000 if v == 1 and c != "B" else 96000
                available = int(not (v == 2 and c == "C"))
                lines.append(
                    f"Lab,{c}{i:02d},04524,{v},{base + v},{unit},{4000 + int(extra)},{available},{base + 5000}"
                )
    return ("\n".join(lines) + "\n").encode()


class Origin:
    def __init__(self, mode, base):
        self.mode = mode
        self.base = base
        self.requests = []
        self.errors = []
        self.connections = 0
        self.edits = []

    def publish(self, state):
        self.body = table(self.base, state, self.mode == "current")
        judged = (
            table(self.base, state, True) if self.mode == "partial-tag" else self.body
        )
        self.etag = '"' + digest(judged) + '"'
        self.edits.append([state, now(), digest(self.body), self.etag])

    async def serve(self, reader, writer):
        self.connections += 1
        key = self.connections
        try:
            while raw := await reader.readline():
                need(raw == b"GET /public.csv HTTP/1.1\r\n")
                head = await reader.readuntil(b"\r\n\r\n")
                host = f"Host: {HOST}:{self.port}\r\n"
                rest = head.decode().removeprefix(host)
                need(rest != head.decode())
                token = rest.removeprefix("If-None-Match: ").strip()
                need(rest == (f"If-None-Match: {token}\r\n\r\n" if token else "\r\n"))
                need(not token or len(token) == 66)
                status = 304 if token == self.etag else 200
                payload = b"" if status == 304 else self.body
                response = "HTTP/1.1 " + (
                    "304 Not Modified" if status == 304 else "200 OK"
                )
                response += f"\r\nDate: {formatdate(usegmt=True)}\r\nCache-Control: no-cache\r\nETag: {self.etag}\r\n"
                if payload:
                    response += (
                        f"Content-Type: text/csv\r\nContent-Length: {len(payload)}\r\n"
                    )
                packet = (response + "\r\n").encode() + payload
                self.requests.append(
                    [key, status, len(raw) + len(head), len(packet), len(payload)]
                )
                writer.write(packet)
                await writer.drain()
        except (OSError, ValueError, KeyError, asyncio.IncompleteReadError) as exc:
            self.errors.append(type(exc).__name__)
        finally:
            writer.close()
            await writer.wait_closed()


class Mirror:
    def __init__(self, path, origin):
        self.path = path
        self.origin = origin
        self.tag = ""
        self.wire = []

    @contextlib.asynccontextmanager
    async def connect(self):
        self.rx, self.tx = await asyncio.open_connection(HOST, self.origin.port)
        try:
            yield
        finally:
            self.tx.close()
            await self.tx.wait_closed()

    async def fetch(self, name, retry=False):
        test = self.tag if not retry and self.origin.mode != "always" else ""
        request = f"GET /public.csv HTTP/1.1\r\nHost: {HOST}:{self.origin.port}\r\n"
        if test:
            request += f"If-None-Match: {test}\r\n"
        sent = (request + "\r\n").encode()
        begin = now()
        self.tx.write(sent)
        await self.tx.drain()
        wire = await self.rx.readuntil(b"\r\n\r\n")
        lines = wire.decode().strip().split("\r\n")
        code = int(lines[0].split(" ")[1])
        headers = dict(x.split(": ", 1) for x in lines[1:])
        tag = headers["ETag"]
        length = int(headers.get("Content-Length", "0"))
        body = await self.rx.readexactly(length)
        record = [self.origin.connections, code, len(sent), len(wire) + length, length]
        need(record == self.origin.requests[-1])
        self.wire.append([name, begin, now(), *record])
        if code == 304:
            need(not body and test == tag and not retry)
            if not self.path.is_file():
                return await self.fetch("refill", True)
        else:
            need(code == 200 and body and headers["Content-Type"] == "text/csv")
            sdk.replace(self.path, body.decode())
            self.tag = tag
        return digest(self.path.read_bytes())


async def trial(folder, mode, protocol):
    price, db, limits = (folder / k for k in ("offer.csv", "device.db", "private.csv"))
    limits.write_text(
        "sku,budget_krw\n"
        + "".join(f"{c}{i:02d},100000\n" for c in "ABCDE" for i in range(16))
    )
    limits.chmod(0o600)
    exe = [sys.executable, *sdk.FLAGS, str(APP)]

    def cli(*args):
        subprocess.run(
            [*exe, *args],
            cwd=folder,
            timeout=5,
            env={},
            check=True,
            stdout=subprocess.PIPE,
        )

    base = now() - 5
    origin = Origin(mode, base)
    mirror = Mirror(price, origin)
    rows = []
    command = [*exe, "mcp", str(db), str(price)]

    @contextlib.asynccontextmanager
    async def listen():
        q = asyncio.Queue()
        async with sdk.listen(command, folder, protocol, q) as client:

            async def read(stage, idle=0):
                begin = now()
                if idle:
                    await asyncio.sleep(idle)
                events = []
                while not q.empty():
                    events.append(q.get_nowait())
                need(None not in events)
                start = now()
                (part,) = (await client.read_resource(sdk.URI)).contents
                need(part.uri == sdk.URI and part.mime_type == "application/json")
                output = json.loads(part.text, object_pairs_hook=sdk.unique)
                rows.append(
                    {
                        "name": stage,
                        "since": begin,
                        "notices": events,
                        "start": start,
                        "end": now(),
                        "mirror": digest(price.read_bytes()),
                        "output": output,
                    }
                )

            yield read

    async with await asyncio.start_server(origin.serve, HOST, 0) as server:
        origin.port = server.sockets[0].getsockname()[1]
        origin.publish("anchor")
        async with mirror.connect():
            await mirror.fetch("anchor")
            cli("enroll", db, price, limits, "--consent")
            async with listen() as read:
                await read("anchor")
        origin.publish("high")
        await asyncio.sleep(0.025)
        origin.publish("gap")
        async with mirror.connect():
            await mirror.fetch("gap")
            async with listen() as read:
                await read("gap")
                origin.publish("full")
                await mirror.fetch("full")
                await read("full", 0.345)
                for _ in range(32):
                    await mirror.fetch("idle")
                await read("idle")
        cli("revoke", db, "B00")
        revoked = now()
        async with mirror.connect():
            await mirror.fetch("revoked")
            async with listen() as read:
                await read("revoked")
        price.unlink()
        evicted = now()
        async with mirror.connect():
            await mirror.fetch("evicted")
            async with listen() as read:
                await read("evicted")
                need(now() < base + 3950)
                await asyncio.sleep((base + 5010 - now()) / 1000)
                await mirror.fetch("expired")
                await read("expired")
        need(not origin.errors and len(origin.requests) == len(mirror.wire))
    print(
        protocol,
        mode,
        [len(r["output"]["items"]) for r in rows],
        file=sys.stderr,
        flush=True,
    )
    return {
        "mode": mode,
        "protocol": protocol,
        "base": base,
        "digits": len(str(origin.port)),
        "wire": mirror.wire,
        "edits": origin.edits,
        "revoked": revoked,
        "evicted": evicted,
        "reads": rows,
    }


async def main():
    need(socket.if_nameindex() == [(1, "lo")] and str(HERE) == "/lab/optional")
    need(version("mcp") == version("mcp-types") == "2.4.1")
    os.umask(0o077)
    data = {
        "python": platform.python_version(),
        "sdk": version("mcp"),
        "plan": sdk.sha(PLAN),
        "app": sdk.sha(APP),
        "client": sdk.sha(Path(__file__)),
        "helper": sdk.sha(Path(sdk.__file__)),
        "trials": [],
    }
    need(sys.argv[1:] in (["--probe"], ["--measure"]))
    for i, protocol in enumerate(sdk.PINS):
        for mode in MODES[:: -1 if i else 1]:
            with tempfile.TemporaryDirectory() as tmp:
                r = await trial(Path(tmp), mode, protocol)
                data["trials"].append(r)
            if sys.argv[1:] == ["--probe"]:
                return
    print(json.dumps(data, separators=(",", ":")))


if __name__ == "__main__":
    asyncio.run(main())
