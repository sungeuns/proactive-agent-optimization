"""Opt-in local subscription. The only output is a private request for verification."""

import contextlib
import os
import select
import subprocess
import time

from tools import offerwatch_catch_delta_cli as api

sync = api.sync
agent = api.agent
need = api.need


def clock():
    return time.time_ns() // 1_000_000


def follow(path, sku, limit, now):
    """Register an item not yet affordable, even if absent from the board."""
    agent.name(sku)
    agent.num(limit)
    agent.num(now)
    with sync.database(path, write=True) as db:
        rec = sync.record(db)
        need(not rec[6])
        board = sync.cached(rec)
        need(0 <= now - board["at"] * 1000 < 5000)
        row = agent.pick(board, sku)
        need(row is None or not row["active"] or row["price"] > limit)
        state = {
            "mode": "episode",
            "scope": agent.context(board),
            "sku": sku,
            "limit": limit,
            "reviewed": [],
            "last": now,
            "allowed": True,
            "counter": 0,
            "pending": None,
            "asof": board["at"],
            "row": row,
        }
        db.execute("INSERT INTO watches VALUES(?,?,NULL)", (sku, agent.encode(state)))
    return {"status": "waiting"}


def confirm(source, path, sku, ticket, quote):
    """Only confirm against the current local merchant snapshot."""
    with sync.database(source) as db:
        record = sync.latest(db)
        need(record is not None)
        sync.checked(record)
        if sync.cursor(path) != record[1]:
            return {"status": "refresh"}
        return sync.device(
            path,
            "confirm",
            {"sku": sku, "ticket": ticket, "quote": quote, "now": clock()},
        )


class Reader:
    """One locally spawned, fixed MCP server. Keep partial lines across reads."""

    def __init__(self, proc):
        self.process = proc
        self.seq = 0
        self.raw = bytearray()
        self.dirty = False
        self.inspected = None

    def receive(self, until):
        while b"\n" not in self.raw:
            need(len(self.raw) <= agent.LIMIT)
            ready = select.select(
                [self.process.stdout],
                [],
                [],
                None if until is None else max(0, until - time.monotonic()),
            )[0]
            if not ready:
                raise TimeoutError
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise BrokenPipeError
            self.raw.extend(chunk)
        raw, _, tail = self.raw.partition(b"\n")
        self.raw = tail
        packet = agent.read(bytes(raw))
        need(packet.get("jsonrpc") == "2.0")
        if "id" not in packet:
            need(
                packet.get("method") == "notifications/resources/updated"
                and packet.get("params") == {"uri": api.server.HEAD}
            )
            self.dirty = True
            return None
        return packet

    def request(self, method, params, expect=True):
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if expect:
            self.seq += 1
            msg["id"] = self.seq
        raw = agent.encode(msg) + b"\n"
        need(self.process.stdin.write(raw) == len(raw))
        if expect:
            until = time.monotonic() + 8
            while time.monotonic() < until:
                response = self.receive(until)
                if response is not None:
                    need(response["id"] == self.seq and "result" in response)
                    return response["result"]
            raise TimeoutError
        return None

    def open(self):
        hello = self.request(
            "initialize",
            {
                "protocolVersion": api.PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "offerwatch-local", "version": "1"},
            },
        )
        need(
            hello["protocolVersion"] == api.PROTOCOL
            and hello["capabilities"]["resources"]["subscribe"] is True
        )
        self.request("notifications/initialized", {}, False)
        self.request("resources/subscribe", {"uri": api.server.HEAD})
        self.dirty = True

    def consume(self, path, initial=False, timeout=None):
        until = None if timeout is None else time.monotonic() + timeout
        while True:
            while not self.dirty:
                need(self.receive(until) is None)
            self.dirty = False
            previous = sync.cursor(path)
            uri = api.server.UPDATES + ("/" + previous if previous else "")
            content = self.request("resources/read", {"uri": uri})["contents"]
            need(
                len(content) == 1
                and content[0]["uri"] == uri
                and content[0]["mimeType"] == "application/json"
            )
            packet = agent.read(content[0]["text"].encode())
            token = sync.install(path, packet)
            # Another process can install this version before we get the signal.
            if not initial and self.inspected == token:
                continue
            inspected = sync.device(path, "inspect", {"now": clock()})
            self.inspected = token
            return {
                "observed": packet["at"],
                "kind": packet["kind"],
                "local": inspected,
            }


@contextlib.contextmanager
def session(source):
    with api.run_server(source) as proc:
        try:
            client = Reader(proc)
            client.open()
            yield client
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()


def listen(source, path):
    """Foreground process only. Never emits messages, orders, or a budget to the store."""
    with session(source) as client:
        first = True
        while True:
            event = client.consume(path, first)
            print(agent.encode(event).decode(), flush=True)
            first = False
