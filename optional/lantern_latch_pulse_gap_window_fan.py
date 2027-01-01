"""HTTP/1.1 fan-out versus concurrent polling and one shared cache.

Only a deterministic synthetic catalog and fixed public paths cross loopback.
One event loop models many independent readers, not independent physical machines.
"""

import argparse
import asyncio
import hashlib
import json
import socket
import time
from pathlib import Path
from xml.etree import ElementTree

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_wire as wire
from .lantern_latch_pulse_relay_host import canonical

STEM = "lantern-latch-pulse-gap-window-fan"
ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = ROOT / "research" / f"{STEM}-plan.ko.md"
PLAN_SHA = "a5d920a4739076b0fdcf61e1a5a329b71d575d07164a51e840f5dd4b779bc8a2"
PIN = "62e54004febf6a62e31c10529ceb9de1f2a237f68c851efad6e8ad1bc857bb0c"
HOST = "127.0.0.1"
BASE = 1800000000000
SIZES = (5, 20, 100)
ROUTES = ("direct", "cache", "fan")
KINDS = ("current_json", "history_json", "current_html", "history_html")
LINKS = ("direct", "upstream", "downstream", "push")
FIELDS = (
    "requests",
    "request_headers",
    "response_headers",
    "request_body",
    "response_body",
)
now = time.monotonic_ns


def catalog():
    for i in range(100):
        p = 92000 + 700 * (i % 17)
        kind = i % 5
        high = 5000 if kind == 3 else 0
        before = p + high
        values = (
            (p + 1000, p),
            (p + 4000, p, p + 2000, p),
            (p + 3000, p),
            (p,),
            (p - 500, p),
        )[kind]
        times = [BASE - t + 100 * i for t in (3200000, 2100000, 200000, 50000)]
        yield (
            f"SKU{i:04d}",
            before,
            p,
            list(zip(times[-len(values) :], values, strict=True)),
        )


CATALOG = tuple(catalog())
OPENINGS = tuple((k, p) for k, p, _, _ in CATALOG)


def body(kind, published=BASE):
    history = kind.startswith("history")
    if kind.endswith("json"):
        items = [
            [sku, p, *([changes] if history else [])] for sku, _, p, changes in CATALOG
        ]
        return json.dumps(
            {
                "published_ms": published,
                "firm_until_ms": published + 5000,
                "items": items,
            },
            separators=(",", ":"),
        ).encode()
    start = f'<table data-published-ms="{published}" data-firm-until-ms="{published + 5000}">'
    parts = [start]
    for sku, _, p, changes in CATALOG:
        parts.append(f"<tr><td>{sku}</td><td>{p}</td>")
        if history:
            parts.extend(f"<td>{at},{price}</td>" for at, price in changes)
        parts.append("</tr>")
    return "".join([*parts, "</table>"]).encode()


def expected(device):
    """Analytical truth from the construction, not the response parser."""
    targets = {}
    for i in range(100):
        k = i % 5
        step = (device + i // 5) % 5
        if k == 4 or (k == 0 and step >= 2):
            continue
        offset = 2100000 if k == 1 and step == 4 else 50000
        targets[f"SKU{i:04d}"] = BASE - offset + 100 * i
    return targets


def decide(raw, kind, device):
    history = kind.startswith("history")
    if kind.endswith("json"):
        doc = json.loads(raw, object_pairs_hook=unique)
        published, firm, items = doc["published_ms"], doc["firm_until_ms"], doc["items"]
    else:
        table = ElementTree.fromstring(raw)
        published = int(table.attrib["data-published-ms"])
        firm = int(table.attrib["data-firm-until-ms"])
        items = []
        for row in table:
            item = [row[0].text, int(row[1].text)]
            if len(row) > 2:
                item.append([list(map(int, c.text.split(","))) for c in row[2:]])
            items.append(item)
    require(firm == published + 5000 and len(items) == 100)
    found = {}
    for i, row in enumerate(items):
        sku, price, *extra = row
        key, opening = OPENINGS[i]
        require(key == sku and len(extra) == int(history))
        cap = 92000 + 700 * (i % 17) + 500 * ((device + i // 5) % 5)
        require(price <= cap)
        if not history:
            if opening > cap:
                found[key] = None
            continue
        latest = previous_at = 0
        previous = opening
        for at, value in extra[0]:
            require(previous_at < at <= published)
            if previous > cap >= value:
                latest = at
            previous_at, previous = at, value
        require(previous == price)
        if latest:
            found[key] = latest
    return published, found


def get(path):
    return (
        f"GET /{path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
    )


def response(kind, length):
    mime = "application/json" if kind.endswith("json") else "text/html"
    return f"HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n".encode()


def post(kind, length):
    return (
        b"POST /publish HTTP/1.1\r\nHost: localhost\r\n"
        + response(kind, length).split(b"\r\n", 1)[1]
    )


ACK = b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n"


def blank():
    return {link: dict.fromkeys(FIELDS, 0) for link in LINKS}


def count(traffic, link, request, reply, upload, download):
    for key, value in zip(
        FIELDS, (1, len(request), len(reply), upload, download), strict=True
    ):
        traffic[link][key] += value


class Trial:
    def __init__(self, route, kind):
        self.route = route
        self.kind = kind
        self.length = len(body(kind))
        self.traffic = blank()
        self.requests = 0
        self.prepared = 0
        self.cache = {}
        self.pushed = asyncio.Event()
        self.errors = []

    def prepare(self, fresh):
        self.prepared += 1
        published = BASE + (now() - self.start) // 1000000 if fresh else BASE
        return body(self.kind, published)

    async def service(self, origin, reader, writer):
        try:
            require(writer.get_extra_info("peername")[0] == HOST)
            head = await reader.readuntil(b"\r\n\r\n")
            if head == post(self.kind, self.length):
                require(not origin and self.route == "fan" and not self.pushed.is_set())
                self.content = await reader.readexactly(self.length)
                self.pushed.set()
                writer.write(ACK)
            else:
                require(head in (get("quote"), get("refresh")))
                fresh = head == get("refresh")
                if origin:
                    self.requests += 1
                    raw = self.prepare(fresh)
                elif self.route == "fan" and not fresh:
                    await self.pushed.wait()
                    raw = self.content
                else:
                    if head not in self.cache:
                        self.cache[head] = asyncio.create_task(
                            self.exchange("upstream", head)
                        )
                    raw = await self.cache[head]
                writer.write(response(self.kind, len(raw)) + raw)
            await writer.drain()
        except (
            ValueError,
            OSError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ) as err:
            self.errors.append(type(err).__name__)
        finally:
            writer.close()
            await writer.wait_closed()

    async def exchange(self, link, head, raw=b""):
        port = self.seller if link in ("direct", "upstream") else self.relay
        r, w = await asyncio.open_connection(HOST, port, family=socket.AF_INET)
        try:
            w.write(head + raw)
            await w.drain()
            data = await r.read()
            top, sep, received = data.partition(b"\r\n\r\n")
            reply = top + sep
            require(reply == (ACK if raw else response(self.kind, self.length)))
            require(len(received) == (0 if raw else self.length))
            count(self.traffic, link, head, reply, len(raw), len(received))
            return received
        finally:
            w.close()
            await w.wait_closed()

    async def publish(self):
        raw = self.prepare(False)
        await self.exchange("push", post(self.kind, len(raw)), raw)

    async def client(self, device, hold):
        route = "direct" if self.route == "direct" else "downstream"
        first = await self.exchange(route, get("quote"))
        if hold and device % 5 == 0:
            await asyncio.sleep(0.9)
        published, found = decide(first, self.kind, device)
        age = (now() - self.start) // 1000
        require(published == BASE)
        retry = None
        if wire.stale(age):
            fresh = await self.exchange(route, get("refresh"))
            stamp, new = decide(fresh, self.kind, device)
            retry = (now() - self.start) // 1000 - (stamp - BASE) * 1000
            require(new == found and stamp > BASE)
        truth = expected(device)
        if self.kind.startswith("history"):
            require(found == truth)
        else:
            require(set(found) == {k for k in truth if int(k[3:]) % 5 == 3})
        return age, retry, len(found), hashlib.sha256(first).hexdigest()

    async def run(self, n, hold):
        async def seller(r, w):
            await self.service(True, r, w)

        async def relay(r, w):
            await self.service(False, r, w)

        async with (
            await asyncio.start_server(seller, HOST, 0, backlog=256) as origin,
            await asyncio.start_server(relay, HOST, 0, backlog=256) as broker,
        ):
            self.seller = origin.sockets[0].getsockname()[1]
            self.relay = broker.sockets[0].getsockname()[1]
            self.start = now()
            tasks = [self.client(i, hold) for i in range(n)]
            if self.route == "fan":
                tasks.append(self.publish())
            results = await asyncio.gather(*tasks)
            require(not self.errors)
        responses = results[:n]
        require(len({r[3] for r in responses}) == 1)
        return {
            "n": n,
            "hold": hold,
            "kind": self.kind,
            "route": self.route,
            "body_sha": responses[0][3],
            "traffic": self.traffic,
            "seller_gets": self.requests,
            "prepared": self.prepared,
            "age_us": sorted(r[0] for r in responses),
            "retry_us": sorted(r[1] for r in responses if r[1] is not None),
            "hits": sum(
                r[2] for r in responses if r[1] is None or not wire.stale(r[1])
            ),
        }


def settings():
    for cycle in range(4):
        for n in SIZES:
            for kind in KINDS if cycle < 3 else ("history_json",):
                for i in range(3):
                    yield n, ROUTES[(i + cycle) % 3], kind, cycle == 3


async def run():
    rows = []
    for n, route, kind, hold in settings():
        rows.append(await asyncio.wait_for(Trial(route, kind).run(n, hold), 8))
    return rows


def validate(row, spec):
    n, route, kind, hold = spec
    keys = (
        "n",
        "route",
        "kind",
        "hold",
        "traffic",
        "seller_gets",
        "prepared",
        "age_us",
        "retry_us",
        "body_sha",
        "hits",
    )
    require(set(row) == set(keys) and tuple(row[k] for k in keys[:4]) == spec)
    require(type(row["hold"]) is bool and type(row["n"]) is int)
    require(all(type(row[k]) is int for k in ("prepared", "seller_gets", "hits")))
    require(row["body_sha"] == hashlib.sha256(body(kind)).hexdigest())
    ages, retries = row["age_us"], row["retry_us"]
    for values in (ages, retries):
        require(
            values == sorted(values) and all(type(v) is int and v > 0 for v in values)
        )
    require(len(ages) == n and len(retries) == sum(map(wire.stale, ages)))
    if hold:
        require(sum(t >= 900000 for t in ages) >= n // 5)
    r = len(retries)
    got = n - sum(map(wire.stale, retries))
    require(row["hits"] == got * (68 if kind.startswith("history") else 20))
    checks = blank()
    length = len(body(kind))
    head = response(kind, length)
    for key, copies in (("quote", n), ("refresh", r)):
        for _ in range(copies):
            count(
                checks,
                "direct" if route == "direct" else "downstream",
                get(key),
                head,
                0,
                length,
            )
        if copies and route != "direct":
            if key == "quote" and route == "fan":
                count(checks, "push", post(kind, length), ACK, length, 0)
            else:
                count(checks, "upstream", get(key), head, 0, length)
    require(canonical(checks) == canonical(row["traffic"]))
    require(
        row["seller_gets"]
        == checks["upstream"]["requests"] + checks["direct"]["requests"]
    )
    require(row["prepared"] == row["seller_gets"] + checks["push"]["requests"])


def check(doc):
    require(set(doc) == {"rows", "plan", "reference", "sent", "may_display"})
    require(doc["plan"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    require(
        doc["reference"] == wire.PIN
        and doc["sent"] is False
        and doc["may_display"] is False
    )
    for row, spec in zip(doc["rows"], settings(), strict=True):
        validate(row, spec)
    return doc


def totals(doc, n=100, route="fan", kind="history_json", hold=False):
    """Costs summed across repetitions, time in microseconds across all devices."""
    rows = [
        r
        for r in doc["rows"]
        if (r["n"], r["route"], r["kind"], r["hold"]) == (n, route, kind, hold)
    ]
    require(rows)
    combined = blank()
    for row in rows:
        for link, bucket in row["traffic"].items():
            for k, v in bucket.items():
                combined[link][k] += v

    def total(k):
        return sum(r[k] for r in rows)

    def span(values):
        return [min(values), max(values)] if values else []

    def size(k):
        return sum(combined[k][key] for key in FIELDS[1:])

    ages = [age for r in rows for age in r["age_us"]]
    retry = [age for r in rows for age in r["retry_us"]]
    total_devices = n * len(rows)
    return {
        "runs": len(rows),
        "devices": total_devices,
        "targets": total_devices * 68,
        "hits": total("hits"),
        "false_current_if_all": total_devices * 32,
        "same_price_hits": total("hits")
        - 20 * (total_devices - sum(map(wire.stale, retry))),
        "seller_gets": total("seller_gets"),
        "seller_pushes": combined["push"]["requests"],
        "prepared": total("prepared"),
        "seller_bytes": sum(size(k) for k in ("direct", "upstream", "push")),
        "device_gets": combined["direct"]["requests"]
        + combined["downstream"]["requests"],
        "device_bytes": size("direct") + size("downstream"),
        "total_bytes": sum(map(size, LINKS)),
        "headers": sum(
            v["request_headers"] + v["response_headers"] for v in combined.values()
        ),
        "payload": len(body(kind)),
        "exchange_count": sum(v["requests"] for v in combined.values()),
        "age_us": span(ages),
        "retry_us": span(retry),
        "refresh": len(retry),
        "held": sum(map(wire.stale, retry)),
    }


def measure():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    return check(
        {
            "rows": asyncio.run(run()),
            "plan": PLAN_SHA,
            "reference": wire.PIN,
            "sent": False,
            "may_display": False,
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(hashlib.sha256(raw).hexdigest() == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        require(not FILE.exists())
        doc = measure()
        with FILE.open("xb") as stream:
            stream.write(canonical(doc))
        print(hashlib.sha256(FILE.read_bytes()).hexdigest())
    else:
        doc = read()
    for route in ROUTES:
        print(route, totals(doc, route=route))
