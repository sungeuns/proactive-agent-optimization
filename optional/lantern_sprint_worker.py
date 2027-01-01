"""Local disposable store only. The parent never opens a store connection."""

import os
import select
import signal
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from tools import lantern_route as route

from .lantern_route_shop import ROOT, need


def helpers():
    """Extract unchanged validators, excluding the two WP-CLI entry points."""
    out = [
        "<?php",
        "if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || getcwd() !== getenv('OW_LAB')) exit(2);",
    ]
    for filename, start, end in [
        ("lantern_route.php", "function ow_route_check(", "if (isset($args))"),
        (
            "lantern_route_cart.php",
            "function ow_route_cart_check(",
            "function ow_route_cart_run(",
        ),
    ]:
        text = (ROOT / "tools" / filename).read_text()
        need(text.count(start) == text.count(end) == 1)
        out.append(text[text.index(start) : text.index(end)])
    return "\n".join(out)


class Worker:
    pid = 10
    sku = "LOC01"

    def __init__(self, child):
        self.child = child
        self.buf = bytearray()
        self.stats = []
        self.pending = False

    def send(self, data):
        need(len(data) < 128 and b"\n" not in data)
        need(self.child.stdin.write(data + b"\n") == len(data) + 1)

    def receive(self):
        deadline = time.monotonic() + 12
        while b"\n" not in self.buf:
            left = deadline - time.monotonic()
            need(left > 0 and select.select([self.child.stdout], [], [], left)[0])
            part = os.read(self.child.stdout.fileno(), 32768)
            need(part and len(self.buf) + len(part) <= 65536)
            self.buf.extend(part)
        line, _, remaining = self.buf.partition(b"\n")
        self.buf = remaining
        return route.tap.peak.decode(bytes(line))

    def end(self):
        stats = self.receive()
        route.fields(stats, "scripts hits bytes")
        need(not self.buf and all(type(v) is int and v >= 0 for v in stats.values()))
        self.stats.append(stats)
        self.pending = False

    def call(self, *, quote=False):
        need(not self.pending)
        self.send(b"quote" if quote else b"read")
        self.pending = True
        snapshot = self.receive()
        if not quote:
            self.end()
        return snapshot

    def carts(self, samples, *, standalone=False):
        need(standalone != self.pending)
        if standalone:
            self.send(b"cart")
            self.pending = True
            need(self.receive() == {"ready": True})
        self.send(route.encode(samples))
        proofs = self.receive()
        self.end()
        need(type(proofs) is list and [p["sample"] for p in proofs] == samples)
        return proofs


@contextmanager
def worker(site):
    with (site.dir / "sprint-helpers.php").open("x") as out:
        out.write(helpers())
    flags = [
        *site.php,
        "-d",
        "opcache.file_cache_only=0",
        "-d",
        "opcache.file_cache=",
        "-d",
        "opcache.memory_consumption=192",
        "-d",
        "opcache.file_update_protection=0",
        "-d",
        "opcache.revalidate_freq=0",
        Path(__file__).with_suffix(".php"),
    ]
    with subprocess.Popen(
        flags,
        cwd=site.root,
        env=site.env,
        bufsize=0,
        start_new_session=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as child:
        proc = Worker(child)
        try:
            yield proc
            child.stdin.close()
            need(not child.wait(timeout=14) and not proc.pending)
            need(not child.stdout.read(1) and not child.stderr.read(1))
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait(timeout=4)
