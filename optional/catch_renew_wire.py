"""Count HTTP/1.1 bytes for public and private rechecks. No public network access."""

import argparse
import hashlib
import json
from collections import Counter
from contextlib import ExitStack
from datetime import date, datetime, timezone
from email.utils import format_datetime

from . import catch_renew_attrition as a

ROOT = a.HERE
PLAN = ROOT / "research/catch-renew-wire-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-wire.json"
PLAN_PIN = "cca4c62e0ac4bd9dffb7c7892b25dd54ebeec3d62554d6e1e493aef882ad8b54"
PIN = "724f8b2ff5354d80df7130b9af3e5c1cdb37ce4a5d88958f554d425311b4084b"
K = (1, 2, 4, 8, 12, 16, 23, 32, 64, 128, 0)  # zero means all lists of that date
WIDTH = 12
DIRECT = ("batch", "saved", "conditional")
ARMS = (*DIRECT, "public", "filter", "union")
FEES = ("recheck", "piggyback", "standalone")
HOST = "store.local"
STATUS = {200: "OK", 204: "No Content", 304: "Not Modified"}


def need(ok):
    if not ok:
        raise ValueError("Invalid price or wire evidence")


def sources():
    need(a.sha(PLAN.read_bytes()) == PLAN_PIN)
    return {
        "plan": PLAN_PIN,
        "archive": a.RAW,
        "aggregate": a.RESULT,
        "codec": a.sha((ROOT / "optional/catch_renew_attrition.py").read_bytes()),
    }


def from_archive():
    """Only for re-derivation from the local zstd fragments with Python 3.14."""
    previous = a.verify()
    panels = a.load()
    prices = {}
    for split, offset in (("train", 0), ("test", 11)):
        series = []
        for i in range(offset, offset + 9):
            (_, first), (day, b), (then, c) = panels[i : i + 3]
            keys, counts = a.cut(first, b, c)
            ref = previous["frames"][split][i - offset]
            need((day, then, counts) == (ref["date"], ref["then"], ref["counts"]))
            values = [[first[k][0], b[k][0], c[k][0] if k in c else None] for k in keys]
            series.append([day, then, values])
        prices[split] = series
    return prices


def select(ids, n):
    """Encode a relay's partial union by positions, complement or bit vector."""
    need(ids and ids == sorted(set(ids)) and 0 <= ids[0] <= ids[-1] < n)
    listed = a.request(ids)
    # At least one byte per omitted index plus its count. Avoid rebuilding a
    # long complement when it cannot win; ties always favour direct positions.
    if len(listed) <= min((n + 7) // 8, n - len(ids) + 1):
        return b"+" + listed
    selected = set(ids)
    rest = [i for i in range(n) if i not in selected]
    bits = bytearray((n + 7) // 8)
    for i in ids:
        bits[i // 8] |= 1 << (i % 8)
    return min((b"+" + listed, b"-" + a.request(rest), b"*" + bytes(bits)), key=len)


def positions(raw, n):
    if raw[:1] == b"*":
        need(len(raw) == 1 + (n + 7) // 8)
        ids = [i for i in range(n) if raw[1 + i // 8] & (1 << (i % 8))]
    else:
        need(raw[:1] in (b"+", b"-"))
        ids = a.read_ids(iter(raw[1:]), n)
        if raw[:1] == b"-":
            skipped = set(ids)
            ids = [i for i in range(n) if i not in skipped]
    need(ids and select(ids, n) == raw)
    return ids


def message(line, headers, body):
    return (
        line + "\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers) + "\r\n"
    ).encode("ascii") + body


class Pipe:
    """Two connected local stream endpoints. HTTPConnection cannot dial a host."""

    def __enter__(self):
        import http.client
        import socket

        class Counted(socket.socket):
            def recv_into(self, buf, *args):
                n = super().recv_into(buf, *args)
                self.data.extend(memoryview(buf)[:n])
                return n

        left, self.server = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        self.peer = Counted(socket.AF_UNIX, socket.SOCK_STREAM, 0, fileno=left.detach())
        self.peer.settimeout(4)
        self.server.settimeout(4)
        self.conn = http.client.HTTPConnection(HOST)
        self.conn.auto_open = 0
        self.conn.sock = self.peer
        return self

    def __exit__(self, *args):
        self.conn.close()
        self.peer.close()
        self.server.close()

    def send(self, method, path, headers, body, expected):
        need(len(expected) < 16384)
        c = self.conn
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in headers:
            c.putheader(k, v)
        c.endheaders(body)
        request = bytearray()
        while len(request) < len(expected):
            part = self.server.recv(len(expected) - len(request))
            need(part)
            request.extend(part)
        need(request == expected)
        return bytes(request)

    def receive(self, response, status, payload):
        need(len(response) < 16384)
        self.peer.data = bytearray()
        self.server.sendall(response)
        with self.conn.getresponse() as reply:
            body = reply.read()
            need(
                reply.status == status
                and body == payload
                and self.peer.data == response
            )
        return body


class Meter:
    """One line per date and hop. Hash both complete messages in arrival order."""

    def __init__(self, pipe=None):
        self.pipe = pipe
        self.counts = [0] * 7
        self.hash = hashlib.sha256()

    def call(self, path, serve, body=None, conditional=False):
        method = "GET" if body is None else "POST"
        headers = [("Host", HOST)]
        if body is not None:
            headers += [
                ("Content-Type", "application/octet-stream"),
                ("Content-Length", str(len(body))),
            ]
        if conditional:
            headers.append(("If-None-Match", '"base"'))
        raw = message(f"{method} {path} HTTP/1.1", headers, body or b"")
        if self.pipe:
            raw = self.pipe.send(method, path, headers, body or b"", raw)
        head, uploaded = raw.split(b"\r\n\r\n", 1)
        command, uri, version = head.split(b"\r\n", 1)[0].decode().split()
        need(version == "HTTP/1.1")
        tag = b'\r\nIf-None-Match: "base"' in head
        status, fields, data = serve(command, uri, uploaded, tag)
        response = message(f"HTTP/1.1 {status} {STATUS[status]}", fields, data)
        if self.pipe:
            data = self.pipe.receive(response, status, data)
        for i, n in enumerate(
            (
                1,
                len(raw),
                len(uploaded),
                len(response),
                len(data),
                status == 204,
                status == 304,
            )
        ):
            self.counts[i] += n
        self.hash.update(raw)
        self.hash.update(response)
        return status, data

    def row(self):
        return [*self.counts, self.hash.hexdigest()]


class Panel:
    def __init__(self, day, then, prices):
        need(date.fromisoformat(day) < date.fromisoformat(then))
        self.path = "/" + (day + then).replace("-", "")
        self.date = format_datetime(
            datetime.fromisoformat(then).replace(tzinfo=timezone.utc), usegmt=True
        )
        self.ids = a.lists(day, len(prices), WIDTH)
        self.prices = prices
        self.values = []
        for first, b, c in prices:
            need(type(first) is int and type(b) is int and first > b > 0)
            need(c is None or type(c) is int and c > 0)
            self.values.append(a.change(b, c))
        self.n = len(self.values)
        self.table = a.packed(self.values, 2)
        self.decoded = a.unpack(self.table, 2, self.n)
        need(self.values == self.decoded)

    def check(self, ids, states):
        for i, state in zip(ids, states, strict=True):
            _, b, c = self.prices[i]
            truth = "unknown" if c is None else "outside" if c > b else c
            need(a.answer(b, state) == truth)

    def reply(self, status, data=b"", public=False, tag=False, hit=False):
        rule = "public, max-age=60" if public else "private, no-store"
        headers = [("Date", self.date), ("Cache-Control", rule)]
        if hit:
            headers.append(("Age", "0"))
        if tag:
            headers.append(("ETag", '"base"' if status == 304 else '"changed"'))
        if status == 200:
            headers += [
                ("Content-Type", "application/octet-stream"),
                ("Content-Length", str(len(data))),
            ]
        else:
            need(not data)
        return status, headers, data

    def serve(self, method, path, body, tag):
        prefix = path[:2]
        need(path.startswith(prefix + self.path))
        rest = path[len(self.path) + 2 :]
        need(tag == (prefix == "/e"))
        if prefix in ("/b", "/u"):
            need(method == "POST" and not rest)
            if prefix == "/b":
                ids = a.read_ids(iter(body), self.n)
                need(ids and body == a.request(ids))
            else:
                ids = positions(body, self.n)
        else:
            need(method == "GET" and not body)
            if prefix == "/p":
                need(not rest and self.n > 0)
                return self.reply(200, self.table, public=True)
            need(prefix in ("/s", "/e", "/i") and rest.startswith("/"))
            group = int(rest[1:])
            need(0 <= group < len(self.ids) and rest == f"/{group:03}")
            ids = self.ids[group]
            if prefix == "/i":
                return self.reply(200, b"".join(a.var(i) for i in ids))
        return self.partial([self.values[i] for i in ids], tag)

    def partial(self, states, tag=False):
        if not any(k for k, _ in states):
            return self.reply(304 if tag else 204, tag=tag)
        return self.reply(200, a.packed(states, 2), tag=tag)

    def unpack(self, ids, reply, tag=False):
        status, body = reply
        if status == 200:
            states = a.unpack(body, 2, len(ids))
        else:
            need(status == (304 if tag else 204) and not body)
            states = [(0, 0)] * len(ids)
        self.check(ids, states)
        return states


def measure(panel, pipes):
    """Use the same measured device POST messages for two trusted relay controls."""
    device, server = pipes
    meters = {name: Meter(device) for name in ("issue", *DIRECT)}
    queries = []
    for j, ids in enumerate(panel.ids):
        suffix = panel.path + f"/{j:03}"
        status, raw = meters["issue"].call("/i" + suffix, panel.serve)
        it = iter(raw)
        need(
            status == 200
            and [a.read(it) for _ in ids] == ids
            and next(it, None) is None
        )
        query = a.request(ids)
        direct = meters["batch"].call("/b" + panel.path, panel.serve, query)
        panel.unpack(ids, direct)
        queries.append((query, direct))
        for name, key, tag in (("saved", "/s", False), ("conditional", "/e", True)):
            got = meters[name].call(key + suffix, panel.serve, conditional=tag)
            panel.unpack(ids, got, tag)
    result = {name: m.row() for name, m in meters.items()}
    result["cache"] = {}
    for k in K:
        public, upstream, union = Meter(device), Meter(server), Meter(server)
        size = k or max(1, len(queries))
        for start in range(0, len(queries), size):
            subset = queries[start : start + size]
            groups = [a.read_ids(iter(raw), panel.n) for raw, _ in subset]
            all_ids = sorted(i for ids in groups for i in ids)
            need(len(all_ids) == len(set(all_ids)))
            if len(all_ids) == panel.n:
                reply = union.call("/p" + panel.path, panel.serve)
            else:
                reply = union.call(
                    "/u" + panel.path, panel.serve, select(all_ids, panel.n)
                )
            selected = dict(zip(all_ids, panel.unpack(all_ids, reply), strict=True))
            cache = {}

            def gateway(method, path, body, tag, cache=cache, upstream=upstream):
                need(
                    method == "GET"
                    and path == "/p" + panel.path
                    and not body
                    and not tag
                )
                hit = path in cache
                if not hit:
                    code, cache[path] = upstream.call(path, panel.serve)
                    need(code == 200)
                return panel.reply(200, cache[path], public=True, hit=hit)

            for ids, (_, direct) in zip(groups, subset, strict=True):
                status, content = public.call("/p" + panel.path, gateway)
                need(status == 200 and content == panel.table)
                visible = [panel.decoded[i] for i in ids]
                panel.check(ids, visible)
                # Both relays regenerate byte-identical direct responses.
                for states in (visible, [selected[i] for i in ids]):
                    code, _, payload = panel.partial(states)
                    need((code, payload) == direct)
        result["cache"][str(k)] = {
            "device": public.row(),
            "origin": upstream.row(),
            "union": union.row(),
        }
    return result


def readings(prices, live):
    with ExitStack() as stack:
        pipes = [stack.enter_context(Pipe()) if live else None for _ in range(2)]
        return {
            key: [measure(Panel(*d), pipes) for d in dates]
            for key, dates in prices.items()
        }


def size(row):
    return row[1] + row[3]


def cost(days, arm, k=0, fee="piggyback"):
    need(arm in ARMS and fee in FEES and k in K)
    origin = client = origin_calls = client_calls = setup = 0
    for day in days:
        if arm in DIRECT:
            shop = device = day[arm]
        else:
            cache = day["cache"][str(k)]
            shop = cache["union" if arm == "union" else "origin"]
            device = cache["device"] if arm == "public" else day["batch"]
        origin += size(shop)
        client += size(device)
        origin_calls += shop[0]
        client_calls += device[0]
        if arm not in ("saved", "conditional"):
            if fee == "standalone":
                setup += size(day["issue"])
                origin_calls += day["issue"][0]
                client_calls += day["issue"][0]
            elif fee == "piggyback":
                setup += day["issue"][4]
    return {
        "origin": origin + setup,
        "device": client + setup,
        "setup": setup,
        "total": origin + setup + (client if arm not in DIRECT else 0),
        "origin_calls": origin_calls,
        "device_calls": client_calls,
    }


def projected(days, k, setup):
    need(type(k) is int and k > 0)
    return setup + sum(
        size(d["cache"]["0"]["origin"]) * ((d["batch"][0] + k - 1) // k) for d in days
    )


def crossing(days, fee, arm, factor):
    need(arm in DIRECT and factor in (1, 10, 100))
    target = cost(days, arm, fee=fee)["origin"]
    setup = cost(days, "public", fee=fee)["setup"]
    for k in range(1, max(d["batch"][0] for d in days) + 1):
        trial = projected(days, k, setup) * factor
        if trial < target or (factor > 1 and trial == target):
            return k
    return None


def summary(days):
    result = {}
    for fee in FEES:
        result[fee] = {
            "all": {arm: cost(days, arm, fee=fee) for arm in ARMS},
            "thresholds": {
                arm: [crossing(days, fee, arm, factor) for factor in (1, 10, 100)]
                for arm in DIRECT
            },
        }
        for k in K:
            if k:
                measured = cost(days, "public", k, fee)
                need(projected(days, k, measured["setup"]) == measured["origin"])
    return result


def support(prices):
    check = {}
    need(set(prices) == {"train", "test"})
    for split, dates in prices.items():
        need(len(dates) == 9)
        before = None
        counts = Counter()
        for day, then, values in dates:
            if before:
                need(before == day)
            before = then
            counts.update(a.classify(*v) for v in values)
        check[split] = dict(counts)
    need(check["test"] == {"same": 4835, "rebound": 1, "missing": 106})
    need(
        check["train"]
        == {"same": 4781, "lower": 1, "partial_rise": 2, "rebound": 5, "missing": 75}
    )
    return check


def capture(prices, live=False):
    fingerprints = sources()
    checks = support(prices)
    traffic = readings(prices, live)
    metrics = {s: summary(days) for s, days in traffic.items()}
    return {
        "inputs": fingerprints,
        "prices": prices,
        "outcomes": checks,
        "traffic": traffic,
        "summary": metrics,
    }


def audit(doc):
    need(doc["inputs"] == sources())
    need(a.encode(capture(doc["prices"])) == a.encode(doc))
    return doc


def verified():
    raw = OUT.read_bytes()
    need(len(raw) < 2000000 and a.sha(raw) == PIN)
    return audit(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="Exchange HTTP over local Unix streams"
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Also reconstruct candidates from the local CC0 archive (Python 3.14)",
    )
    args = parser.parse_args()
    doc = verified()
    if args.raw:
        need(from_archive() == doc["prices"])
    if args.replay:
        need(a.encode(capture(doc["prices"], live=True)) == a.encode(doc))
    for fee, comparison in doc["summary"]["test"].items():
        print(fee, "origin, device, all links")
        for arm, bill in comparison["all"].items():
            print(arm, bill["origin"], bill["device"], bill["total"])
        print("public k to beat, reach 10x and 100x", comparison["thresholds"])


if __name__ == "__main__":
    main()
