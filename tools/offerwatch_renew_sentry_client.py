"""Trusted local host for one anonymous regional price. No OS or network access for delivery."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from select import select

from tools import offerwatch_renew_retract as retract
from tools import offerwatch_renew_retract_observer as observer
from tools import offerwatch_renew_sentry as control
from tools import offerwatch_renew_sentry_mcp as seller

r, w, show = retract.runner, control.w, control.show
need = w.need


class Source:
    """Start only the host's own bundle. No publisher-supplied commands or paths."""

    def __init__(self, app, path):
        self.command = [
            sys.executable,
            "-I",
            "-B",
            "-S",
            str(Path(app).resolve(strict=True)),
            "public",
            str(Path(path).absolute()),
        ]
        self.child = None
        self.seq = 0
        self.buffer = bytearray()
        self.notifications = 0
        self.dirty = False
        self.reads = 0

    def __enter__(self):
        need(self.child is None)
        self.child = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        try:
            info = self.call(
                "initialize",
                {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "offerwatch-local", "version": "0.1"},
                },
            )
            need(
                info["protocolVersion"] == "2025-11-25"
                and info["capabilities"]["resources"]["subscribe"] is True
            )
            self.write({"jsonrpc": "2.0", "method": "notifications/initialized"})
            need(self.call("resources/subscribe", {"uri": seller.URI}) == {})
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *args):
        proc = self.child
        self.child = None
        if proc is not None:
            with proc:
                proc.stdin.close()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        self.buffer.clear()
        self.dirty = False

    def write(self, msg):
        data = (w.p.pack(msg) + "\n").encode("ascii")
        need(len(data) < 4096 and self.child.stdin.write(data) == len(data))

    def receive(self, until):
        fd = self.child.stdout.fileno()
        while b"\n" not in self.buffer:
            need(len(self.buffer) < 8192)
            if not select([fd], [], [], max(0, until - time.monotonic()))[0]:
                return None
            chunk = os.read(fd, 8192)
            need(chunk)
            self.buffer.extend(chunk)
        line, _, self.buffer = self.buffer.partition(b"\n")
        need(len(line) < 8192)
        result = json.loads(
            line,
            object_pairs_hook=r.unique,
            parse_constant=r.reject,
            parse_float=r.reject,
        )
        need(type(result) is dict and result.get("jsonrpc") == "2.0")
        if "method" in result:
            need(
                result["method"] == "notifications/resources/updated"
                and result["params"]["uri"] == seller.URI
                and "id" not in result
            )
            self.dirty = True
            self.notifications += 1
        return result

    def call(self, method, params):
        self.seq += 1
        self.write(
            {"jsonrpc": "2.0", "id": self.seq, "method": method, "params": params}
        )
        until = time.monotonic() + 1.5
        while time.monotonic() < until:
            msg = self.receive(until)
            need(msg is not None)
            if "method" not in msg:
                need(
                    type(msg.get("id")) is int
                    and msg["id"] == self.seq
                    and "result" in msg
                    and "error" not in msg
                )
                return msg["result"]
        raise TimeoutError

    def changed(self, wait_ms=0):
        need(w.p.number(wait_ms, 2001))
        if not self.dirty:
            msg = self.receive(time.monotonic() + wait_ms / 1000)
            need(msg is None or "method" in msg)
        return self.dirty

    def read(self):
        self.dirty = False
        self.reads += 1
        reply = self.call("resources/read", {"uri": seller.URI})
        (doc,) = reply["contents"]
        need(doc["uri"] == seller.URI and doc["mimeType"] == "application/json")
        return json.loads(
            doc["text"],
            object_pairs_hook=r.unique,
            parse_float=r.reject,
            parse_constant=r.reject,
        )


class Guard:
    """A single current grant. Caller closes its own screen on False or any error."""

    def __init__(self, path, handle, source):
        self.path, self.handle, self.source = path, handle, source
        need(show.check(path, handle))
        with w.local(path, readonly=True) as d:
            need(show.live(d, handle, w.now(), show.monotonic()))
            self.gate = control.Sentry(d["scope"], d["rows"][-1], w.now())
        self.reason = None
        self.primed = False
        self.cleanup_failed = False

    def remember(self):
        """A fresh process must not extend an active price or accept a rollback."""
        row = self.gate.current
        base = self.gate.original["price"][0]
        with w.local(self.path) as data:
            need(show.live(data, self.handle, w.now(), show.monotonic()))
            if "sentry" in data:
                original, known, limit = data["sentry"]
                need(row == known or 0 < row[0] - known[0] <= row[1] - known[1])
                if base == original:
                    self.gate.expires = min(limit, self.gate.expires)
            data["sentry"] = [base, row, self.gate.expires]

    def stop(self, reason):
        if not self.reason:
            self.reason = reason
            try:
                control.discard(self.path, self.handle)
            except r.ERRORS + (RuntimeError,):
                self.cleanup_failed = True
        return False

    def check(self, *, refresh=False, wait_ms=0):
        if self.reason:
            return False
        try:
            if not self.primed or refresh or self.source.changed(wait_ms):
                price = self.source.read()
                if not self.gate.change(price, w.now(), latest=True):
                    if self.gate.stopped == "terms":
                        retract.change(
                            self.path, self.gate.original["scope"], self.gate.current[0]
                        )
                    return self.stop(self.gate.stopped)
                self.remember()
                self.primed = True
            if not self.gate.live(w.now()) or not show.check(self.path, self.handle):
                return self.stop("inactive")
            return True
        except r.ERRORS + (RuntimeError,):
            return self.stop("unavailable")

    def finish(self, observation):
        if not self.check(refresh=True):
            return {"status": "stale"}
        result = observer.seen(self.path, self.handle, observation)
        if result["status"] == "confirmed":
            self.reason = "confirmed"
        else:
            self.stop(result["status"])
        return result
