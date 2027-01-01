"""Exercise local seller changes and reconnection using a real MCP stdio pipe."""

import json
import os
import select
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

from tools import offerwatch_renew_lotsync as sync
from tools import offerwatch_renew_lotsync_mcp as mcp

check = sync.check
PARAM = {"uri": mcp.URI}
SKUS = ["OW-Q", "OW-S"]
UPDATE = "notifications/resources/updated"


def encode(data):
    return json.dumps(data, separators=(",", ":"), sort_keys=True).encode()


def replace(path, frame):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        output.write(encode(frame))
    os.replace(output.name, path)


class Client:
    def __init__(self, child):
        self.child = child
        self.seq = self.notices = self.count = self.traffic = 0
        self.inbox = bytearray()

    def send(self, data):
        raw = encode({"jsonrpc": "2.0", **data}) + b"\n"
        self.traffic += len(raw)
        self.child.stdin.write(raw)
        self.child.stdin.flush()

    def receive(self):
        until = monotonic() + 5
        while b"\n" not in self.inbox:
            check(
                len(self.inbox) <= 65536
                and select.select(
                    [self.child.stdout], [], [], max(0, until - monotonic())
                )[0]
            )
            buf = os.read(self.child.stdout.fileno(), 8192)
            check(buf)
            self.inbox.extend(buf)
        raw, _, self.inbox = self.inbox.partition(b"\n")
        self.traffic += len(raw) + 1
        data = sync.lot.base.parse(bytes(raw))
        check(data["jsonrpc"] == "2.0")
        if "method" in data:
            check(data["method"] == UPDATE and data["params"] == PARAM)
            self.notices += 1
        return data

    def call(self, method, params):
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params})
        while True:
            msg = self.receive()
            if "method" not in msg:
                check(msg["id"] == self.seq and "error" not in msg)
                return msg["result"]

    def connect(self, subscribe=True):
        hello = self.call(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "clientInfo": {"name": "LotSyncDemo", "version": "1"},
                "capabilities": {},
            },
        )
        check(
            hello["protocolVersion"] == "2025-11-25"
            and hello["capabilities"]["resources"]["subscribe"]
        )
        self.send({"method": "notifications/initialized"})
        if subscribe:
            self.call("resources/subscribe", PARAM)

    def read(self):
        (row,) = self.call("resources/read", PARAM)["contents"]
        check(row["uri"] == mcp.URI and row["mimeType"] == "application/json")
        data = sync.lot.base.parse(row["text"].encode("ascii"))
        sync.validate(data, "shop", SKUS)
        self.count += 1
        return data


@contextmanager
def server(app, path, subscribe=True):
    args = [
        sys.executable,
        "-I",
        "-B",
        "-S",
        str(app),
        "serve",
        str(path),
        "shop",
        *SKUS,
    ]
    with subprocess.Popen(
        args, stdout=subprocess.PIPE, stdin=subprocess.PIPE, env={}
    ) as child:
        try:
            client = Client(child)
            client.connect(subscribe)
            yield client
        finally:
            try:
                child.stdin.close()
                check(child.wait(timeout=5) == 0)
            except BaseException:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                raise


def trial(app, frames, path, back):
    watcher = sync.Watch("shop", SKUS, 2, 1, 4000, 292000)
    log = []

    def apply(now, frame):
        log.append(watcher.step(now, frame))

    a, b, c, d, e, _ = frames
    replace(path, a)
    with server(app, path) as one:
        apply(a["observed"], one.read())
        replace(path, b)
        check(one.receive().get("method") == UPDATE)
        apply(b["observed"], one.read())
    # Reader is disconnected when c is published. It must not retrieve past prices.
    replace(path, c)
    apply(c["observed"], None)
    replace(path, d if back else e)
    with server(app, path) as two:
        at = (d if back else e)["observed"]
        apply(at, two.read())
        apply(at, two.read())
        if back:
            replace(path, e)
            check(two.receive().get("method") == UPDATE)
            apply(e["observed"], two.read())
        apply(e["observed"], c)
        two.call("resources/unsubscribe", PARAM)
    events = [row["action"] for row in log if row["action"] != "hold"]
    check(events == (["display", "withdraw"] if back else []))
    check(log[3]["gap"] == int(not back) and log[4]["source"] == "duplicate")
    check(log[-1]["source"] == "older" and not log[-1]["visible"])
    return {
        "back": back,
        "actions": events,
        "notices": one.notices + two.notices,
        "reads": one.count + two.count,
        "log": log,
    }


def demo(app, filename):
    pub = sync.Publisher("shop", SKUS)
    frames = []
    with open(filename, "rb") as f:
        for _ in range(6):
            row = sync.lot.base.parse(f.readline(65537))
            frames.append(pub.publish(row["local"], row["observed"])[0])
        check(not f.read(1))
    check([v["seq"] for v in frames] == [1, 2, 3, 3, 4, 4])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp).resolve() / "board.json"
        return [trial(app, frames, path, back) for back in (True, False)]
