"""One read-only HTTPS endpoint for a fixed merchant's public Source journal."""

import gzip
import re
import secrets
import threading
import zlib
from pathlib import Path

from tools import offerwatch_catch_source as seller

wake = seller.wake
need = wake.need
VERSION = "OfferWatch-Sync-1"
ROUTE = "/offerwatch/v1/sync"
BOUND = seller.MAX_FILE + 65536
DIGEST = r"[0-9a-f]{64}"
REQUEST = {"version", "series", "profile", "nonce", "offset", "prefix"}
ERRORS = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    RecursionError,
    OverflowError,
    IndexError,
)


def request(series, prior):
    wake.name(series, wake.SERIES)
    need(type(prior) is bytes and len(prior) <= seller.MAX_FILE)
    return {
        "version": VERSION,
        "series": series,
        "profile": seller.PROFILE,
        "nonce": secrets.token_hex(16),
        "offset": len(prior),
        "prefix": seller.stamp(prior),
    }


def check(row, series):
    need(type(row) is dict and set(row) == REQUEST)
    need(row["series"] == series and row["profile"] == seller.PROFILE)
    need(row["version"] == VERSION)
    wake.name(row["nonce"], r"[0-9a-f]{32}")
    wake.name(row["prefix"], DIGEST)
    offset = row["offset"]
    need(type(offset) is int and 0 <= offset <= seller.MAX_FILE)
    return offset


def packet(series, path, message):
    need(type(message) is bytes and 0 < len(message) <= 512)
    row = wake.decode(message)
    need(wake.encode(row) == message)
    offset = check(row, series)
    raw = wake.source.load(path)
    need(offset <= len(raw) and (not offset or raw[offset - 1] == 10))
    need(seller.stamp(memoryview(raw)[:offset]) == row["prefix"])
    meta = wake.source.metadata(raw, series)
    need(meta["end"] <= wake.millis() // 1000)
    header = wake.encode(
        dict(row, size=len(raw), end=meta["end"], sha256=meta["sha256"])
    )
    payload = gzip.compress(raw[offset:], compresslevel=6, mtime=0)
    need(len(header) + 1 <= 1024 and len(header) + 1 + len(payload) <= BOUND)
    return header + b"\n" + payload


def unpack(prior, row, body):
    """Validate request binding, exact gzip framing and every reconstructed line."""
    need(type(body) is bytes and 0 < len(body) <= BOUND)
    split = body.find(b"\n", 0, 1024)
    need(split > 0)
    header = wake.decode(body[:split])
    need(type(header) is dict and wake.encode(header) == body[:split])
    need(set(header) == REQUEST | {"size", "end", "sha256"})
    offset = check(row, row["series"])
    need(wake.encode({k: header[k] for k in REQUEST}) == wake.encode(row))
    need(len(prior) == offset and seller.stamp(prior) == row["prefix"])
    size = header["size"]
    wake.positive(size, seller.MAX_FILE)
    wake.positive(header["end"])
    wake.name(header["sha256"], DIGEST)
    need(size >= offset)
    stream = zlib.decompressobj(31)
    suffix = stream.decompress(memoryview(body)[split + 1 :], size - offset + 1)
    need(stream.eof and not stream.unused_data and not stream.unconsumed_tail)
    need(len(suffix) == size - offset)
    raw = prior + suffix
    meta = wake.source.metadata(raw, row["series"])
    need(meta["sha256"] == header["sha256"] and meta["end"] == header["end"])
    need(meta["end"] <= wake.millis() // 1000)
    return raw, meta


def application(series, public_path):
    """Create one WSGI application. The operator provides TLS and request limits."""
    wake.name(series, wake.SERIES)
    path = Path(public_path)
    need(
        path.is_absolute() and path.resolve() == path and not path.name.startswith(".")
    )
    active = threading.Lock()

    def serve(env, start_response):
        status, body = "503 Service Unavailable", b""
        if active.acquire(blocking=False):
            try:
                need(
                    env["REQUEST_METHOD"] == "POST"
                    and env["wsgi.url_scheme"] == "https"
                )
                need(env["PATH_INFO"] == ROUTE and not env.get("QUERY_STRING"))
                need(not env.get("SCRIPT_NAME"))
                need(
                    env["CONTENT_TYPE"] == "application/json"
                    and env["HTTP_CACHE_CONTROL"] == "no-store"
                )
                need(
                    all(
                        not env.get("HTTP_" + key)
                        for key in (
                            "TRANSFER_ENCODING",
                            "CONTENT_ENCODING",
                            "COOKIE",
                            "AUTHORIZATION",
                        )
                    )
                )
                length = env["CONTENT_LENGTH"]
                need(re.fullmatch(r"[1-9][0-9]{0,2}", length) and int(length) <= 512)
                message = env["wsgi.input"].read(int(length))
                need(len(message) == int(length))
                body = packet(series, path, message)
                status = "200 OK"
            except ERRORS:
                status = "400 Bad Request"
            finally:
                active.release()
        start_response(
            status,
            [
                ("Cache-Control", "no-store"),
                ("Content-Type", "application/octet-stream"),
                ("Content-Length", str(len(body))),
            ],
        )
        return [body]

    return serve
