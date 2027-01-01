"""Small fixed-format offline bridge. Only use operator-approved local inputs."""

import json
import os
import re
import select
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

URI = "offerwatch://local/cart-checks"
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
ID = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}"
FORM = "<p>판매자 {} 상품 {} 배송지 {} 판 {} 관측 {}ms 단가 {}원 배송료 {}원 판매 가능 {} 종료 {}ms</p>"
PATTERN = re.compile(
    FORM.format(f"({ID})", f"({ID})", r"([0-9]{5})", *([r"([0-9]{1,16})"] * 6))
)


def require(ok):
    if not ok:
        raise ValueError("Invalid public shipping evidence or local session")


def validate(rows):
    require(type(rows) is list and 1 <= len(rows) <= 2)
    last = None
    for row in rows:
        require(type(row) is list and len(row) == 9)
        _shop, _sku, area, rev, seen, unit, shipping, stock, end = row
        require(
            all(type(x) is str and re.fullmatch(ID, x) for x in row[:3])
            and re.fullmatch(r"[0-9]{5}", area)
        )
        require(all(type(x) is int and 0 <= x < 10**15 for x in row[3:]))
        require(
            0 < rev
            and 0 < seen < end
            and 0 < unit < 10**10
            and shipping < 10**10
            and stock in (0, 1)
        )
        if last:
            require(row[:3] == last[:3] and last[3] + 1 == rev and last[4] < seen)
        last = row


def pack(rows, fmt):
    validate(rows)
    if fmt == "html":
        return "".join(FORM.format(*row) for row in rows).encode()
    require(fmt == "json")
    return json.dumps(
        {"fields": HEADER.split(","), "rows": rows}, separators=(",", ":")
    ).encode()


def unpack(data, fmt):
    require(type(data) is bytes and 0 < len(data) <= 4096)
    if fmt == "html":
        rows = [[*m[:3], *map(int, m[3:])] for m in PATTERN.findall(data.decode())]
    else:
        d = json.loads(data)
        require(type(d) is dict and "rows" in d)
        rows = d["rows"]
    require(pack(rows, fmt) == data)
    return rows


def csv(rows):
    validate(rows)
    return (
        HEADER + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows)
    ).encode()


def update(path, raw):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(raw)
    os.replace(f.name, path)


def proof(before, now, cap, last_seen, at, *, consent):
    """Require a new observed threshold crossing after the last handled revision."""
    validate([before, now])
    require(
        type(at) is type(cap) is type(last_seen) is int and min(at, cap, last_seen) >= 0
    )
    return (
        consent is True
        and last_seen < before[3]
        and before[7] == now[7] == 1
        and before[5] + before[6] > cap >= now[5] + now[6]
        and now[4] <= at < min(now[8], now[4] + 30001)
    )


def cli(app, *args):
    return [sys.executable, "-I", "-B", "-S", str(app), *map(str, args)]


class Session:
    """One local CartChecks subprocess using the 2025-11-25 resource interface."""

    def __init__(self, process):
        self.process = process
        self.count = 0
        self.notices = 0

    def read(self, timeout):
        if not select.select([self.process.stdout], [], [], max(0, timeout))[0]:
            return None
        line = self.process.stdout.readline(65537)
        require(line.endswith(b"\n") and len(line) <= 65536)
        return json.loads(line)

    def event(self, msg):
        require(
            msg
            == {
                "jsonrpc": "2.0",
                "method": "notifications/resources/updated",
                "params": {"uri": URI},
            }
        )
        self.notices += 1

    def request(self, method, params):
        self.count += 1
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if method != "notifications/initialized":
            msg["id"] = self.count
        self.process.stdin.write(json.dumps(msg).encode() + b"\n")
        if "id" not in msg:
            return None
        for _ in range(6):
            reply = self.read(6)
            require(type(reply) is dict)
            if "method" in reply:
                self.event(reply)
                continue
            require(reply.get("id") == self.count and "result" in reply)
            return reply["result"]
        raise ValueError("Too many wake notifications")

    def items(self):
        (doc,) = self.request("resources/read", {"uri": URI})["contents"]
        require(doc["uri"] == URI and doc["mimeType"] == "application/json")
        return json.loads(doc["text"])["items"]

    def wake(self, seconds):
        msg = self.read(seconds)
        if msg is None:
            return False
        self.event(msg)
        return True

    def start(self):
        version = "2025-11-25"
        r = self.request(
            "initialize",
            {
                "protocolVersion": version,
                "clientInfo": {"name": "local-check", "version": "1"},
                "capabilities": {},
            },
        )
        require(
            r["protocolVersion"] == version
            and r["capabilities"]["resources"]["subscribe"]
        )
        self.request("notifications/initialized", {})
        require(self.request("resources/subscribe", {"uri": URI}) == {})


@contextmanager
def listen(app, db, path):
    with subprocess.Popen(
        cli(app, "mcp", db, path),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as child:
        try:
            session = Session(child)
            session.start()
            yield session
        finally:
            child.stdin.close()
            try:
                rc = child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                raise
            require(rc == 0)
