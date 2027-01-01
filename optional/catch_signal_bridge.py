"""Read the Node device's verified local price copy over MCP stdio. No user actions."""

import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = "2026-07-28"
PREFIX = "io.modelcontextprotocol/"
LATEST = "offerwatch://local/latest"
HISTORY = "offerwatch://local/journal"
MIME = {LATEST: "application/json", HISTORY: "application/x-ndjson"}
FILTER = {"resourceSubscriptions": [LATEST]}
SERIES = "Store"
AT = 1700000000
TOTALS = (99000, 102000, 99000)


def need(ok):
    if not ok:
        raise ValueError("hold")


def helper():
    if __package__:
        from . import catch_signal_node

        return catch_signal_node
    if (HERE / "OfferWatch-Sync.pyz").is_file():
        spec = importlib.util.spec_from_file_location(
            "_signal_node", HERE / "catch_signal_node.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    # Allow the same isolated command from the repository's optional directory.
    need(HERE.name == "optional" and (HERE / "catch_kit.py").is_file())
    sys.path.insert(0, str(HERE.parent))
    from optional import catch_signal_node

    return catch_signal_node


def canonical(data):
    return json.dumps(
        data, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def exact(value, expected):
    need(canonical(value) == canonical(expected))


def fixture(n):
    """Independent reference, without using the CSV reader or journal writer."""
    need(1 <= n <= len(TOTALS))
    result = bytearray()
    for i, total in enumerate(TOTALS[:n], 1):
        edits = [["BOOK", total]]
        if i == 1:
            edits.append(["PEN", 2000])
        row = [
            "OfferWatch-Pages-1",
            SERIES,
            0 if i == 1 else AT + i - 1,
            AT + i,
            [[AT + i, edits]],
        ]
        result.extend(canonical(row) + b"\n")
    return bytes(result)


def metadata(raw, n):
    return {
        "series": SERIES,
        "lines": n,
        "bytes": len(raw),
        "end": AT + n,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


class Subscription:
    """A single listener with one outstanding read. Fail closed on overlap."""

    def __init__(self, channel):
        self.io = channel
        self.serial = 0
        self.subscription = None
        self.acknowledged = self.updates = 0

    def send(self, method, **values):
        self.serial += 1
        values["_meta"] = {
            PREFIX + "protocolVersion": VERSION,
            PREFIX + "clientCapabilities": {},
            PREFIX + "clientInfo": {"name": "offerwatch-bridge", "version": "1"},
        }
        self.io.send({"method": method, "id": self.serial, "params": values})

    def receive(self):
        msg = self.io.next(time.monotonic() + 3)
        need(type(msg) is dict and msg.get("jsonrpc") == "2.0")
        return msg

    def request(self, method, **values):
        self.send(method, **values)
        msg = self.receive()
        need(set(msg) == {"jsonrpc", "id", "result"})
        exact(msg["id"], self.serial)
        result = msg["result"]
        need(result["resultType"] == "complete")
        return result

    def notice(self, method, **params):
        need(self.subscription is not None)
        params["_meta"] = {PREFIX + "subscriptionId": self.subscription}
        exact(self.receive(), {"jsonrpc": "2.0", "method": method, "params": params})

    def start(self):
        need(self.subscription is None)
        info = self.request("server/discover")
        need(
            type(info["supportedVersions"]) is list
            and VERSION in info["supportedVersions"]
        )
        exact(info["capabilities"], {"resources": {"subscribe": True}})
        self.send("subscriptions/listen", notifications=FILTER)
        self.subscription = self.serial
        self.notice("notifications/subscriptions/acknowledged", notifications=FILTER)
        self.acknowledged += 1

    def updated(self):
        self.notice("notifications/resources/updated", uri=LATEST)
        self.updates += 1

    def read(self, uri):
        result = self.request("resources/read", uri=uri)
        (item,) = result["contents"]
        need(item["uri"] == uri and item["mimeType"] == MIME[uri])
        need(type(item["text"]) is str)
        return item["text"].encode("ascii")

    def snapshot(self, n, previous=b""):
        first = self.read(LATEST)
        raw = self.read(HISTORY)
        need(self.read(LATEST) == first)
        need(raw.startswith(previous) and raw == fixture(n))
        need(canonical(metadata(raw, n)) == first)
        return raw

    def stop(self):
        self.io.send(
            {
                "method": "notifications/cancelled",
                "params": {"requestId": self.subscription},
            }
        )
        self.subscription = None


@contextmanager
def session(lab, executable, replica):
    """The only resource is the selected local public history and its metadata."""
    command = [sys.executable, "-I", "-B", "-S", executable, "mcp", SERIES, replica]
    with subprocess.Popen(
        command,
        cwd="/",
        env={},
        bufsize=0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as child:
        try:
            stream = Subscription(lab.wake.wire.Client(child, SERIES))
            stream.start()
            yield stream
            stream.stop()
            child.stdin.close()
            need(child.wait(timeout=3) == 0)
        finally:
            if child.poll() is None:
                child.kill()


def sync_once(node, root, home, origin, n):
    """Wait for a completely finished process and check its durable bytes."""
    with node.launch(root, home, 1) as child:
        out, err = child.communicate(timeout=5)
        need(child.returncode == 0 and not err)
    receipt, done = map(json.loads, out.splitlines())
    raw = (home / ".prices.jsonl").read_bytes()
    need(raw == fixture(n))
    exact(
        receipt,
        {
            "type": "receipt",
            "reason": "start",
            "status": "synced",
            "lines": n,
            "end": AT + n,
            "sha256": metadata(raw, n)["sha256"],
        },
    )
    exact(
        done,
        {
            "type": "done",
            "status": "checked",
            "lines": n,
            "frames": 1,
            "receipts": 1,
            "displayed": False,
        },
    )
    need(origin.drain())
    return raw


def enroll(wake, path, raw):
    """Synthetic device time for the opt-out check only, never a real consent."""
    watch = {"series": SERIES, "sku": "BOOK", "cap": 100000, "stop": AT + 60}
    need(wake.device.handle(path, ["arm", AT * 1000], watch)["status"] == "armed")
    need(consume(wake, path, raw, 1) == "waiting")


def consume(wake, path, raw, n):
    snapshot = wake.Snapshot(SERIES, AT + n, raw)
    return wake.consume(path, snapshot, lambda: (AT + n) * 1000 + 100)["status"]


def demo():
    node = helper()
    app, lab, sample = node.sources()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        executable = root / node.APP
        executable.write_bytes(app)
        (root / node.JS).write_bytes((node.HERE / node.JS).read_bytes())
        home = root / "device"
        replica = home / ".prices.jsonl"
        public = root / "journal"
        local = root / "withdrawn.db"
        reads = []
        with lab.host(SERIES, public, None) as origin:
            origin.trust(home)

            def post(n, fee):
                lab.wire.seller.publish(SERIES, public, sample(AT + n, fee))
                need(public.read_bytes() == fixture(n))
                origin.publish(n)

            post(1, 4000)
            initial = sync_once(node, root, home, origin, 1)
            with session(lab, executable, replica) as stream:
                before = stream.snapshot(1)
                need(before == initial == public.read_bytes())
                reads.append(before.count(b"\n"))
                enroll(lab.wake, local, before)
                post(2, 7000)
                need(
                    lab.wake.device.handle(local, ["withdraw"])["status"] == "withdrawn"
                )
                post(3, 4000)
                # The MCP server is up, but neither change has reached the device.
                stale = stream.snapshot(1, before)
                need(stale == initial != public.read_bytes())
                reads.append(stale.count(b"\n"))
                recovered = sync_once(node, root, home, origin, 3)
                stream.updated()
                after = stream.snapshot(3, stale)
                need(after == recovered == public.read_bytes())
                reads.append(after.count(b"\n"))
                need(consume(lab.wake, local, after, 3) == "withdrawn")
            with session(lab, executable, replica) as restarted:
                current = restarted.snapshot(3, after)
                need(current == public.read_bytes())
                reads.append(current.count(b"\n"))
                consent = consume(lab.wake, local, current, 3)
                need(consent == "withdrawn")
            stats = origin.stats()
            need(stats["events"] == stats["sync"] == 2 and stats["frames"] == 2)
            need(
                stats["check"] == stats["busy"] == stats["bad"] == stats["errors"] == 0
            )
        return {
            "status": "checked",
            "synthetic": True,
            "protocol": VERSION,
            "lines": reads,
            "added": reads[2] - reads[1],
            "subscriptions": stream.acknowledged + restarted.acknowledged,
            "updates": stream.updates + restarted.updates,
            "sync": stats["sync"],
            "totals": [
                json.loads(line)[4][0][1][0][1] for line in current.splitlines()
            ],
            "sha256": metadata(current, 3)["sha256"],
            "withdrawal": consent,
            "displayed": False,
            "checkouts": stats["check"],
        }


if __name__ == "__main__":
    try:
        need(len(sys.argv) == 1)
        print(json.dumps(demo(), sort_keys=True))
    except PermissionError:
        print("hold permission", file=sys.stderr)
        raise SystemExit(2) from None
    except (
        ValueError,
        OSError,
        RuntimeError,
        EOFError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        ImportError,
        AttributeError,
        subprocess.SubprocessError,
        sqlite3.Error,
    ):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None
