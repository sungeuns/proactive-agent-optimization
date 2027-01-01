"""Measure a fixed chronology over loopback with identity and gzip responses."""

import asyncio
import base64
import gzip
import json
import socket
import sys
from email.utils import formatdate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from optional import catch_renew_crossing_host as audit

need = audit.need
HOST = "127.0.0.1"
PLAN = ROOT / "research/catch-renew-crossing-host-codec-plan.ko.md"
KEYS = {
    "time": ("Last-Modified", "If-Modified-Since"),
    "tag": ("ETag", "If-None-Match"),
    "always": ("ETag", None),
}


async def sample(doc):
    base = doc["base"]
    bodies = audit.corpus(base)
    states = ("anchor", "gap", "full")
    zipped = {k: gzip.compress(bodies[k], mtime=0) for k in states}
    dates = {s: formatdate(t / 1000, usegmt=True) for s, t, *_ in doc["edits"]}
    observations = []
    for encoding in ("identity", "gzip"):
        for mode, (validator, condition) in KEYS.items():
            result, errors = [], []
            ledger = []

            async def serve(
                reader, writer, env=(encoding, validator, condition, ledger, errors)
            ):
                enc, key, cond, ledger, errors = env
                port = writer.get_extra_info("sockname")[1]
                try:
                    for state in ("anchor", "gap", *(["full"] * 33)):
                        raw = await reader.readuntil(b"\r\n\r\n")
                        parts = raw.decode().strip().split("\r\n")
                        need(parts[0] == "GET /public.csv HTTP/1.1")
                        headers = dict(s.split(": ", 1) for s in parts[1:])
                        need(
                            headers["Host"] == f"{HOST}:{port}"
                            and headers["Accept-Encoding"] == enc
                        )
                        packed = zipped[state] if enc == "gzip" else bodies[state]
                        token = (
                            dates[state]
                            if key == "Last-Modified"
                            else '"' + audit.sha(packed) + '"'
                        )
                        cached = bool(cond and headers.get(cond) == token)
                        status = "304 Not Modified" if cached else "200 OK"
                        head = (
                            f"HTTP/1.1 {status}\r\nDate: {formatdate(usegmt=True)}\r\n"
                            f"Cache-Control: no-cache\r\nVary: Accept-Encoding\r\n{key}: {token}\r\n"
                        )
                        if not cached:
                            if enc == "gzip":
                                head += "Content-Encoding: gzip\r\n"
                            head += f"Content-Type: text/csv\r\nContent-Length: {len(packed)}\r\n"
                        response = (head + "\r\n").encode() + (
                            b"" if cached else packed
                        )
                        ledger.append([len(raw), len(response)])
                        writer.write(response)
                        await writer.drain()
                except (
                    OSError,
                    ValueError,
                    KeyError,
                    asyncio.IncompleteReadError,
                ) as exc:
                    errors.append(type(exc).__name__)
                finally:
                    writer.close()
                    await writer.wait_closed()

            async with await asyncio.start_server(serve, HOST, 0) as srv:
                port = srv.sockets[0].getsockname()[1]
                rx, tx = await asyncio.open_connection(HOST, port)
                previous, token = None, None
                try:
                    for i in range(35):
                        request = f"GET /public.csv HTTP/1.1\r\nHost: {HOST}:{port}\r\nAccept-Encoding: {encoding}\r\n"
                        if condition and token:
                            request += f"{condition}: {token}\r\n"
                        sent = (request + "\r\n").encode()
                        tx.write(sent)
                        await tx.drain()
                        head = await rx.readuntil(b"\r\n\r\n")
                        parts = head.decode().strip().split("\r\n")
                        code = int(parts[0].split(" ")[1])
                        headers = dict(x.split(": ", 1) for x in parts[1:])
                        body = await rx.readexactly(
                            int(headers.get("Content-Length", "0"))
                        )
                        if code == 200:
                            token = headers[validator]
                            previous = (
                                gzip.decompress(body) if encoding == "gzip" else body
                            )
                        else:
                            need(
                                code == 304
                                and previous
                                and token == headers[validator]
                                and not body
                            )
                        need([len(sent), len(head) + len(body)] == ledger[i])
                        result.append(
                            [
                                code,
                                len(sent),
                                len(head) + len(body),
                                len(body),
                                len(previous),
                            ]
                        )
                    need(not errors and len(ledger) == 35)
                finally:
                    tx.close()
                    await tx.wait_closed()
            observations.append(
                {
                    "encoding": encoding,
                    "mode": mode,
                    "digits": len(str(port)),
                    "wire": result,
                    "last": audit.sha(previous),
                }
            )
    return {
        "gzip": {k: base64.b64encode(v).decode() for k, v in zipped.items()},
        "trials": observations,
    }


async def main():
    need(
        sys.argv[1:] == ["--measure"]
        and socket.if_nameindex() == [(1, "lo")]
        and str(ROOT) == "/lab"
    )
    raw = audit.PATH.read_bytes()
    trials = json.loads(raw)["trials"]
    print(
        json.dumps(
            {
                "reference": audit.sha(raw),
                "plan": audit.sha(PLAN.read_bytes()),
                "probe": audit.sha(Path(__file__).read_bytes()),
                "results": [await sample(x) for x in trials],
            },
            separators=(",", ":"),
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
