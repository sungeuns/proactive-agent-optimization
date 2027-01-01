"""Explicit one-shot pull from a local operator's fixed merchant configuration."""

import fcntl
import http.client
import os
import re
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

from tools import offerwatch_catch_source_cli as base
from tools import offerwatch_catch_sync as wire

seller, wake, need = wire.seller, wire.wake, wire.need
COPY = ".prices.jsonl"
BINDING = ".binding"
TIME = 3
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
FAIL = wire.ERRORS + (
    zlib.error,
    http.client.HTTPException,
    subprocess.SubprocessError,
    EOFError,
)


def read(path, limit, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return b""
        raise
    need(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid())
    need(stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= limit)
    return wake.source.load(path)


def settings(home, lab):
    config = wake.decode(read(home / "trust.json", 1024))
    need(type(config) is dict and set(config) == {"series", "origin", "profile"})
    wake.name(config["series"], wake.SERIES)
    need(config["profile"] == seller.PROFILE)
    origin = config["origin"]
    need(type(origin) is str and origin.startswith("https://"))
    host = origin[8:]
    if lab:
        wake.name(host, r"127\.0\.0\.1:[1-9][0-9]{3,4}")
        host, port = host.split(":")
        port = int(port)
        need(1024 <= port <= 65535)
        ca = read(home / "ca.pem", 65536)
    else:
        labels = host.split(".")
        need(
            2 <= len(labels)
            and len(host) <= 253
            and re.fullmatch(r"[a-z]{2,63}", labels[-1])
        )
        need(all(re.fullmatch(LABEL, s) for s in labels))
        port, ca = 443, b""
    scope = seller.stamp(
        wake.encode([wire.VERSION, config, seller.stamp(ca) if ca else ""])
    )
    return scope, config["series"], host, port, ca


def remaining(start):
    left = TIME - (time.monotonic() - start)
    need(0 < left <= TIME)
    return left


def exchange(host, port, ca, message, start):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.hostname_checks_common_name = False
    if ca:
        ctx.load_verify_locations(cadata=ca.decode("ascii"))
    else:
        ctx.load_default_certs()
    conn = http.client.HTTPSConnection(
        host, port, timeout=remaining(start), context=ctx
    )
    try:
        conn.request(
            "POST",
            wire.ROUTE,
            body=message,
            headers={
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
                "Connection": "close",
            },
        )
        with conn.getresponse() as reply:
            need(reply.status == 200)
            headers = reply.headers
            need(headers.get_all("Cache-Control") == ["no-store"])
            need(headers.get_all("Content-Type") == ["application/octet-stream"])
            need(
                "Transfer-Encoding" not in headers and "Content-Encoding" not in headers
            )
            values = headers.get_all("Content-Length", [])
            need(len(values) == 1 and re.fullmatch(r"[1-9][0-9]{0,7}", values[0]))
            size = int(values[0])
            need(size <= wire.BOUND and reply.length == size)
            body = bytearray()
            while len(body) < size:
                remaining(start)
                chunk = reply.read1(min(65536, size - len(body)))
                need(chunk)
                body.extend(chunk)
            remaining(start)
            return bytes(body)
    finally:
        conn.close()


def pin(fd, home, scope, prior):
    file = home / BINDING
    pending = read(file, 512, True)
    digest = seller.stamp(prior)
    if pending:
        entry = wake.decode(pending)
        need(type(entry) is list and wake.encode(entry) == pending)
        key, previous, target = entry
        need(key == scope and digest in (previous, target))
        wake.name(previous, wire.DIGEST)
        wake.name(target, wire.DIGEST)
    else:
        need(not prior)
    # Only actually installed bytes can become a committed prefix after a crash.
    stable = wake.encode([scope, digest, digest])
    if stable != pending:
        seller.install(fd, file, pending, stable)
    return stable


def commit(fd, home, prior, raw, scope, stable, check):
    journal = home / COPY
    binding = home / BINDING
    digest = seller.stamp(raw)
    intent = wake.encode([scope, seller.stamp(prior), digest])
    check(stable)
    if prior == raw:
        return
    seller.install(fd, binding, stable, intent)
    with tempfile.TemporaryDirectory(dir=home) as folder:
        path = Path(folder) / "next"
        with path.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        check(intent)
        if prior:
            os.replace(path, journal)
        else:
            os.link(path, journal)
        os.fsync(fd)
    seller.install(fd, binding, intent, wake.encode([scope, digest, digest]))


def sync(directory, *, lab=False):
    start = time.monotonic()
    home = Path(directory).absolute()
    need(home.resolve() == home and type(lab) is bool)
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        need(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        config = settings(home, lab)
        scope, series, host, port, ca = config
        prior = read(home / COPY, seller.MAX_FILE, True)
        stable = pin(fd, home, scope, prior)
        row = wire.request(series, prior)
        message = wake.encode(row)
        body = exchange(host, port, ca, message, start)
        raw, meta = wire.unpack(prior, row, body)

        def check(binding):
            need(os.path.samestat(info, home.lstat()))
            need(settings(home, lab) == config and read(home / BINDING, 512) == binding)
            need(read(home / COPY, seller.MAX_FILE, True) == prior)
            need(meta["end"] <= wake.millis() // 1000)
            remaining(start)

        commit(fd, home, prior, raw, scope, stable, check)
        remaining(start)
        return dict(
            meta,
            status="synced" if prior != raw else "unchanged",
            request_bytes=len(message),
            received_bytes=len(body),
        )
    finally:
        os.close(fd)


def run():
    args = sys.argv[1:]
    if args[:1] not in (["sync"], ["sync-lab"], ["sync-demo"]):
        return base.run()
    try:
        if args == ["sync-demo"]:
            from tools.offerwatch_catch_sync_lab import demo

            wake.emit(demo())
        else:
            op, directory = args
            need(op in ("sync", "sync-lab"))
            wake.emit(sync(directory, lab=op == "sync-lab"))
    except FAIL:
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
