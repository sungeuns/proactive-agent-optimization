"""Two measured HTTP/1.1 hops. Offline replay uses the same packets without sockets."""

import argparse
import gzip
import hashlib
import json
import socket
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
from email.utils import formatdate
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/measured/lantern-sparse-wire.json"
PLAN = ROOT / "research/lantern-sparse-wire-plan.ko.md"
PIN = "84aee376cdbdd4079ca116897865bf5cda2f36edcd12960d8318c8226375820f"
MODES = ("batch", "saved", "catalog", "revision", "ids", "prices", "public", "audit")
TOPICS = ("revision", "ids", "prices")
COUNT = 1024
TICKS = 24
PUBLIC = "public, max-age=30, must-revalidate"
PRIVATE = "private, no-cache"
FINAL = "private, no-store"
KEYS = tuple(100000 + (i * 673 % COUNT) for i in range(COUNT))
RATES = {k: 100000 + 100 * ((k * 577) % 499) for k in KEYS}


def require(ok):
    if not ok:
        raise ValueError("Unexpected sparse transport evidence")


@dataclass(frozen=True)
class Group:
    scenario: str
    size: int = 16
    width: int = 8
    same: bool = False

    def watched(self, i):
        begin = 0 if self.same else i * self.width
        return tuple(sorted(KEYS[begin : begin + self.width]))


CASES = {
    "quiet": Group("quiet"),
    "sparse": Group("sparse"),
    "steady": Group("steady"),
    "dense": Group("dense"),
    "overlap": Group("sparse", same=True),
    "single": Group("sparse", size=1),
    "four": Group("sparse", size=4),
    "narrow": Group("sparse", width=1),
    "wide": Group("sparse", width=32),
    "gap": Group("gap"),
    "omitted": Group("omitted"),
    "thirty_two": Group("sparse", size=32),
    "crowd": Group("sparse", size=128),
    "half": Group("sparse", size=128, width=4),
    "mass": Group("sparse", size=256, width=4),
    "gap_short": Group("gap_short"),
    "omitted_short": Group("omitted_short"),
}


def changes(case, t):
    if not t or case == "quiet":
        return ()
    if case == "sparse":
        return (KEYS[0],) if t in (3, 5, 17, 19) else ()
    if case in ("gap_short", "omitted_short"):
        return (KEYS[0],) if t in (3, 4) else ()
    if case in ("gap", "omitted"):
        if t in (3, 6):
            return (KEYS[0],)
        return (KEYS[-1],) if t in (4, 7) else ()
    size = 256 if case == "dense" else 1
    return tuple(KEYS[(73 * ((t - 1) // 2) + i) % COUNT] for i in range(size))


def encode(x):
    return json.dumps(x, separators=(",", ":"), sort_keys=True).encode("ascii")


def query(path, ids):
    return "/" + path + "?ids=" + ",".join(str(i) for i in sorted(ids))


def selected(path):
    return tuple(map(int, path.split("=", 1)[1].split(",")))


@lru_cache(maxsize=4096)
def packet(body):
    zipped = gzip.compress(body, compresslevel=6, mtime=0)
    coding = "Content-Encoding: gzip\r\n"
    tag = 'W/"' + hashlib.sha256(body).hexdigest() + '"'
    if len(zipped) + len(coding) < len(body):
        return tag, coding, zipped
    return tag, "", body


def request(path, tag):
    conditional = "If-None-Match: " + tag + "\r\n" if tag else ""
    return f"GET {path} HTTP/1.1\r\nHost: shop.test\r\nAccept-Encoding: gzip\r\n{conditional}\r\n".encode()


def reply(item, previous, t, cached):
    policy, body = item
    tag, coding, content = packet(body)
    date = formatdate(1798416000 + 60 * t, usegmt=True)
    cached_age = "Age: 0\r\n" if cached else ""
    headers = f"Date: {date}\r\nCache-Control: {policy}\r\nVary: Accept-Encoding\r\n{cached_age}"
    if policy != FINAL:
        headers += f"ETag: {tag}\r\n"
        if tag == previous:
            return f"HTTP/1.1 304 Not Modified\r\n{headers}\r\n".encode()
    return (
        f"HTTP/1.1 200 OK\r\n{headers}Content-Type: application/json\r\n"
        f"{coding}Content-Length: {len(content)}\r\n\r\n"
    ).encode() + content


def parse(wire):
    first, content = wire.split(b"\r\n\r\n", 1)
    status, *lines = first.decode().split("\r\n")
    headers = dict(row.split(": ", 1) for row in lines)
    require(len(content) == int(headers.get("Content-Length", 0)))
    if headers.get("Content-Encoding") == "gzip":
        content = gzip.decompress(content)
    return status.split()[1], headers, content


class Stream:
    """Sequential loopback sockets, one endpoint pair per persistent connection."""

    def __init__(self, stack, live):
        self.live = live
        if not live:
            return
        address = "127.0.0.1"
        with socket.socket() as listener:
            listener.settimeout(5)
            listener.bind((address, 0))
            listener.listen(1)
            client = stack.enter_context(
                socket.create_connection(listener.getsockname(), timeout=5)
            )
            peer, addr = listener.accept()
            stack.enter_context(peer)
            require(addr[0] == address)
        for channel in (client, peer):
            channel.settimeout(5)
            channel.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.directions = (
            (client, stack.enter_context(peer.makefile("rb"))),
            (peer, stack.enter_context(client.makefile("rb"))),
        )

    def send(self, payload, response=False):
        if not self.live:
            return payload
        channel, reader = self.directions[response]
        require(len(payload) < 32000)
        channel.sendall(payload)
        n = 0
        head = []
        while True:
            line = reader.readline(8192)
            require(line.endswith(b"\r\n"))
            head.append(line)
            if line == b"\r\n":
                break
            if line.startswith(b"Content-Length: "):
                n = int(line.split()[1])
        data = b"".join(head) + reader.read(n)
        require(data == payload)
        return data


class Source:
    def __init__(self, group):
        self.group = group
        self.values = RATES.copy()
        self.revision = 0
        self.event = []

    def advance(self, t):
        ids = changes(self.group.scenario, t)
        for key in ids:
            self.values[key] = (
                RATES[key] - 10000 if self.values[key] == RATES[key] else RATES[key]
            )
        if ids and not (t == 3 and self.group.scenario.startswith("omitted")):
            self.revision += 1
            self.event = self.pairs(ids)
        return ids

    def pairs(self, ids):
        return [[i, self.values[i]] for i in sorted(ids)]

    def get(self, path):
        if path == "/catalog":
            return PUBLIC, encode(self.pairs(KEYS))
        if path[1:] in TOPICS:
            events = {
                "revision": [],
                "ids": [i for i, _ in self.event],
                "prices": self.event,
            }
            return PUBLIC, encode([self.revision, events[path[1:]]])
        if path.startswith("/account/"):
            return PRIVATE, encode(
                self.pairs(self.group.watched(int(path.rsplit("/", 1)[1])))
            )
        require(path.startswith(("/batch?ids=", "/verify?ids=")))
        return (FINAL if path.startswith("/verify") else PUBLIC), encode(
            self.pairs(selected(path))
        )


FIELDS = (
    "edge",
    "edge_tx",
    "edge_rx",
    "edge_304",
    "origin",
    "origin_tx",
    "origin_rx",
    "origin_304",
    "cache",
    "final",
    "private",
    "list",
    "feed",
    "gaps",
    "checks",
    "expected",
    "on_time",
    "late",
    "mismatch",
)


class Cache:
    def __init__(self, stream, shop):
        self.stream = stream
        self.shop = shop
        self.records = {}
        self.expiry = {}

    def forward(self, wire):
        p, h, _ = parse(wire)
        old = h.get("If-None-Match")
        m = self.metrics
        if self.expiry.get(p) == self.t:
            m["cache"] += 1
        else:
            previous = packet(self.records[p][1])[0] if p in self.records else old
            outbound = self.stream.send(request(p, previous))
            route, headers, _ = parse(outbound)
            require(route == p)
            raw = self.stream.send(
                reply(
                    self.shop.get(route), headers.get("If-None-Match"), self.t, False
                ),
                True,
            )
            status, meta, body = parse(raw)
            m["origin"] += 1
            m["origin_tx"] += len(outbound)
            m["origin_rx"] += len(raw)
            m["origin_304"] += status == "304"
            if meta["Cache-Control"] != PUBLIC:
                return raw
            if status == "200":
                self.records[p] = (PUBLIC, body)
            else:
                require(
                    status == "304" and previous == meta["ETag"] and p in self.records
                )
            self.expiry[p] = self.t
        return reply(self.records[p], old, self.t, True)


class Reader:
    def __init__(self, edge, link, index):
        self.edge = edge
        self.link = link
        self.watched = edge.shop.group.watched(index)
        self.private = f"/account/{index:02}"
        self.hold = {}
        self.current = {}
        self.cursor = None

    def fetch(self, path):
        tag, rep = self.hold.get(path, (None, None))
        req = self.link.send(request(path, tag))
        raw = self.link.send(self.edge.forward(req), True)
        status, headers, content = parse(raw)
        m = self.edge.metrics
        m["edge"] += 1
        m["edge_tx"] += len(req)
        m["edge_rx"] += len(raw)
        m["edge_304"] += status == "304"
        if path.startswith("/verify"):
            m["final"] += 1
        elif path.startswith("/account/"):
            m["private"] += 1
        elif path.startswith("/batch"):
            m["list"] += 1
        else:
            m["feed"] += 1
        if status == "304":
            require(tag == headers["ETag"] and rep is not None)
            return rep
        require(status == "200")
        result = json.loads(content)
        if headers["Cache-Control"] != FINAL:
            self.hold[path] = (headers["ETag"], result)
        return result

    def batch(self, ids):
        if ids:
            self.current.update(self.fetch(query("batch", ids)))

    def recover(self, mode):
        if mode in ("public", "catalog"):
            table = dict(self.fetch("/catalog"))
            self.current = {i: table[i] for i in self.watched}
        else:
            self.batch(self.watched)

    def check(self, mode, t):
        if mode == "saved":
            self.current.update(self.fetch(self.private))
        elif mode in ("batch", "catalog"):
            self.recover(mode)
        else:
            revision, event = self.fetch("/" + (mode if mode in TOPICS else "prices"))
            if (
                not t
                or mode == "revision"
                and revision != self.cursor
                or mode == "audit"
                and t % 4 == 0
            ):
                self.recover(mode)
            elif revision != self.cursor:
                if revision != self.cursor + 1:
                    self.edge.metrics["gaps"] += 1
                    self.recover(mode)
                elif mode == "ids":
                    self.batch(set(event).intersection(self.watched))
                else:
                    self.current.update((i, v) for i, v in event if i in self.watched)
            self.cursor = revision


def run(group, mode, live=False):
    shop = Source(group)
    log = []
    active = [set() for _ in range(group.size)]
    seen = [set() for _ in range(group.size)]
    with ExitStack() as stack:
        edge = Cache(Stream(stack, live), shop)
        people = [Reader(edge, Stream(stack, live), i) for i in range(group.size)]
        for t in range(TICKS + 1):
            edge.t = t
            edge.metrics = m = Counter()
            changed = shop.advance(t)
            for i, person in enumerate(people):
                fresh = {
                    k for k in person.watched if 100 * shop.values[k] <= 95 * RATES[k]
                }
                new = fresh - active[i]
                m["expected"] += len(new)
                active[i] = fresh
                if group.scenario.startswith("gap") and t in (3, 4):
                    continue
                m["checks"] += 1
                person.check(mode, t)
                require(person.current.keys() == set(person.watched))
                m["mismatch"] += sum(
                    person.current[k] != shop.values[k] for k in person.watched
                )
                observed = {
                    k for k, v in person.current.items() if 100 * v <= 95 * RATES[k]
                }
                seen[i].intersection_update(observed)
                proposals = observed - seen[i]
                if proposals:
                    verified = dict(person.fetch(query("verify", proposals)))
                    require(all(verified[k] == shop.values[k] for k in proposals))
                    hits = {k for k in proposals if 100 * verified[k] <= 95 * RATES[k]}
                    m["on_time"] += len(hits & new)
                    m["late"] += len(hits - new)
                    seen[i].update(hits)
            log.append([len(changed), *[m[f] for f in FIELDS]])
    return log


def summarize(log):
    metrics = {
        field: sum(row[i] for row in log)
        for i, field in enumerate(("changed", *FIELDS))
    }
    for hop in ("edge", "origin"):
        metrics[hop + "_bytes"] = metrics[hop + "_tx"] + metrics[hop + "_rx"]
    metrics["both_bytes"] = metrics["origin_bytes"] + metrics["edge_bytes"]
    metrics["missed"] = metrics["expected"] - metrics["on_time"] - metrics["late"]
    return metrics


def experiment(live=False):
    rows = {
        name: {mode: run(group, mode, live) for mode in MODES}
        for name, group in CASES.items()
    }
    return {
        "fields": ["changed", *FIELDS],
        "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "records": rows,
        "summary": {
            name: {key: summarize(vals) for key, vals in data.items()}
            for name, data in rows.items()
        },
    }


def verify(data):
    require(hashlib.sha256(encode(data)).hexdigest() == PIN)
    require(encode(data) == encode(experiment()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.measure:
        print(encode(experiment(True)).decode())
    else:
        verify(json.loads(REPORT.read_bytes()))
        print(f"Verified {len(CASES) * len(MODES)} two-hop HTTP comparisons")
