"""A local, one-server MCP consumer. Only public series and path reach the child."""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from select import select
from time import monotonic

from tools import offerwatch_catch_finish_mcp as source
from tools.lantern_latch_pulse_gap_window_overlap_run import decode, encode, need

MAX_REPLY = 2 * source.follow.MAX_FILE + 8192
NOTICE = {
    "jsonrpc": "2.0",
    "method": "notifications/resources/updated",
    "params": {"uri": source.LATEST},
}


class Refresh(ValueError):
    """An append raced the two reads. No partial state may reach a device."""


class Client:
    def __init__(self, child, series):
        self.child = child
        self.series = series
        self.buffer = bytearray()
        self.serial = 0
        self.dirty = False
        self.stats = {
            "sent_bytes": 0,
            "received_bytes": 0,
            "signals": 0,
            "metadata": 0,
            "journals": 0,
        }

    def send(self, packet):
        raw = encode({"jsonrpc": "2.0", **packet}) + b"\n"
        need(len(raw) < 4096)
        stream = self.child.stdin
        need(stream.write(raw) == len(raw))
        stream.flush()
        self.stats["sent_bytes"] += len(raw)

    def next(self, until):
        fd = self.child.stdout.fileno()
        start = 0
        while True:
            pos = self.buffer.find(b"\n", start)
            if pos >= 0:
                need(0 < pos <= MAX_REPLY)
                packet = decode(bytes(self.buffer[:pos]))
                del self.buffer[: pos + 1]
                need(type(packet) is dict and packet.get("jsonrpc") == "2.0")
                return packet
            start = len(self.buffer)
            need(start <= MAX_REPLY)
            left = until - monotonic()
            if left <= 0 or not select([fd], [], [], left)[0]:
                return None
            chunk = os.read(fd, 65536)
            if not chunk:
                raise EOFError
            self.stats["received_bytes"] += len(chunk)
            self.buffer.extend(chunk)

    def notice(self, packet):
        need(packet == NOTICE)
        self.stats["signals"] += 1
        self.dirty = True

    def wait(self, until):
        if not self.dirty:
            packet = self.next(until)
            if packet is None:
                return False
            self.notice(packet)
        self.dirty = False
        return True

    def request(self, method, params, until):
        self.serial += 1
        self.send({"id": self.serial, "method": method, "params": params})
        while True:
            packet = self.next(until)
            if packet is None:
                raise TimeoutError
            if "id" not in packet:
                self.notice(packet)
                continue
            need(type(packet["id"]) is int and packet["id"] == self.serial)
            if (
                packet.keys() == {"jsonrpc", "id", "error"}
                and type(packet["error"]) is dict
                and packet["error"].get("code") == -32001
            ):
                raise Refresh
            need(
                packet.keys() == {"jsonrpc", "id", "result"}
                and type(packet["result"]) is dict
            )
            return packet["result"]

    def start(self, until, subscribe=True):
        info = self.request(
            "initialize",
            {
                "protocolVersion": source.VERSION,
                "clientInfo": {"name": "offerwatch-device", "version": "1"},
                "capabilities": {},
            },
            until,
        )
        need(
            info["protocolVersion"] == source.VERSION
            and info["capabilities"]["resources"]["subscribe"] is True
        )
        self.send({"method": "notifications/initialized"})
        if subscribe:
            need(
                self.request("resources/subscribe", {"uri": source.LATEST}, until) == {}
            )

    def read(self, uri, until):
        self.stats["metadata" if uri == source.LATEST else "journals"] += 1
        result = self.request("resources/read", {"uri": uri}, until)
        (item,) = result["contents"]
        need(item["uri"] == uri and type(item["text"]) is str)
        return item["text"]

    def pair(self, until, previous=None):
        """Check the advertised bytes again after the body. A timeout aborts the session."""
        card = self.read(source.LATEST, until)
        if previous is not None and previous == card:
            return None
        journal = self.read(source.JOURNAL, until)
        meta = source.validate(card, journal, self.series)
        if self.read(source.LATEST, until) != card:
            raise Refresh
        return card, meta["end"], journal.encode("ascii")


@contextmanager
def connect(series, path, until, app=None, subscribe=True):
    """Always run our own stdio server with an empty environment and isolated Python."""
    if app is None:
        app = Path(__file__).parent.parent
    argv = [
        sys.executable,
        "-I",
        "-B",
        "-S",
        str(app),
        "mcp",
        series,
        str(Path(path).absolute()),
    ]
    with subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={},
        cwd="/",
        bufsize=0,
    ) as child:
        try:
            client = Client(child, series)
            client.start(until, subscribe)
            yield client
        finally:
            child.stdin.close()
            child.stdout.close()
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=2)
