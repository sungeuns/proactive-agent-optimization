"""Prepare public bytes once per committed revision. Private loopback study only."""

import gzip
import io
import threading
import time
from dataclasses import dataclass

from tools import offerwatch_catch_sync as wire

seller, wake, need = wire.seller, wire.wake, wire.need


@dataclass(frozen=True)
class Prepared:
    raw: bytes
    end: int
    digest: str
    entries: tuple


def prepare(series, raw, previous):
    if previous:
        need(raw.startswith(previous.raw))
    meta = wake.source.metadata(raw, series)
    need(meta["end"] <= wake.millis() // 1000)
    offsets = {0, len(raw)}
    if previous:
        offsets.add(len(previous.raw))
    entries = tuple(
        (
            offset,
            seller.stamp(memoryview(raw)[:offset]),
            gzip.compress(raw[offset:], compresslevel=6, mtime=0),
        )
        for offset in sorted(offsets)
    )
    return Prepared(raw, meta["end"], meta["sha256"], entries)


def answer(series, item, data):
    need(0 < len(data) <= 512)
    row = wake.decode(data)
    need(wake.encode(row) == data)
    offset = wire.check(row, series)
    need(item.end <= wake.millis() // 1000)
    for size, prefix, payload in item.entries:
        if size == offset:
            need(prefix == row["prefix"])
            header = wake.encode(
                dict(row, size=len(item.raw), end=item.end, sha256=item.digest)
            )
            need(
                len(header) + 1 <= 1024 and len(header) + 1 + len(payload) <= wire.BOUND
            )
            return header + b"\n" + payload
    return None


class Stage:
    """One publisher. Readers see a complete immutable generation or a hold."""

    def __init__(self, series, path, parallel=10):
        self.fallback = wire.application(series, path)
        self.series = series
        self.path = path
        self.gate = threading.BoundedSemaphore(parallel)
        self.mutex = threading.Lock()
        self.current = None
        self.log = []
        self.hits = self.misses = 0

    def refresh(self):
        with self.mutex:
            start = time.monotonic_ns()
            cpu = time.thread_time_ns()
            raw = wake.source.load(self.path)
            if self.current and raw == self.current.raw:
                return
            version = prepare(self.series, raw, self.current)
            need(wake.source.load(self.path) == raw)
            self.current = version
            self.log.append(
                {
                    "sha256": version.digest,
                    "bytes": len(raw),
                    "stored": sum(len(packet) for _, _, packet in version.entries),
                    "cpu_ns": time.thread_time_ns() - cpu,
                    "elapsed_ns": time.monotonic_ns() - start,
                    "ready": wake.millis(),
                }
            )

    def __call__(self, env, start_response):
        if not self.gate.acquire(blocking=False):
            return self.reply(start_response, "503 Service Unavailable")
        try:
            item = self.current
            if item is None:
                return self.reply(start_response, "503 Service Unavailable")
            # This lab only stages the exact requests accepted by the frozen
            # Sync endpoint. A missing cursor goes to that endpoint unchanged.
            try:
                need(
                    env["REQUEST_METHOD"] == "POST"
                    and env["wsgi.url_scheme"] == "https"
                )
                need(env["PATH_INFO"] == wire.ROUTE and not env.get("QUERY_STRING"))
                need(
                    not env.get("SCRIPT_NAME")
                    and env["CONTENT_TYPE"] == "application/json"
                )
                need(env["HTTP_CACHE_CONTROL"] == "no-store")
                for field in (
                    "CONTENT_ENCODING",
                    "TRANSFER_ENCODING",
                    "COOKIE",
                    "AUTHORIZATION",
                ):
                    need(not env.get("HTTP_" + field))
                length = env["CONTENT_LENGTH"]
                wake.name(length, r"[1-9][0-9]{0,2}")
                need(int(length) <= 512)
                body = env["wsgi.input"].read(int(length))
                need(type(body) is bytes and len(body) == int(length))
                raw = wake.source.load(self.path)
                if raw != item.raw:
                    return self.reply(start_response, "503 Service Unavailable")
                result = answer(self.series, item, body)
                if result is None:
                    with self.mutex:
                        self.misses += 1
                    return self.fallback(
                        env | {"wsgi.input": io.BytesIO(body)}, start_response
                    )
                else:
                    with self.mutex:
                        self.hits += 1
            except wire.ERRORS:
                return self.reply(start_response, "400 Bad Request")
            return self.reply(start_response, "200 OK", result)
        finally:
            self.gate.release()

    @staticmethod
    def reply(start, status, body=b""):
        start(
            status,
            [
                ("Cache-Control", "no-store"),
                ("Content-Type", "application/octet-stream"),
                ("Content-Length", str(len(body))),
            ],
        )
        return [body]
