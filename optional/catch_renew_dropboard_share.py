"""Local HTTP origin replay. Count origin, never assume free last-mile delivery."""

import http.client
import json
import random
import socket
import sys
import threading
from collections import Counter
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import catch_renew_dropboard as exp

b = exp.board
need = b.need
OUT = exp.DATA.with_name("catch-renew-dropboard-share.json")
PLAN = exp.PLAN.with_name("catch-renew-dropboard-share-plan.ko.md")
PIN = "79a914927069d64e280231d830c92120203f4dd2228a55cfe696f2c50c7332e9"
FILES = ("prices.jsonl", "drops.jsonl", "windows.jsonl")
GROUPS = ("separate", "pages1", "pages5", "both1", "both5")


def watches():
    rng = random.Random(34526)
    return [
        {
            sku: rng.randrange(95, 120) * 1000
            for sku in sorted(rng.sample(exp.SKUS, rng.randint(1, 8)))
        }
        for _ in range(100)
    ]


def archive():
    out = {}
    for s, page in exp.inputs()["pages"].items():
        d = b.day(s)
        out[d] = {name: page[name].encode("ascii") for name in FILES}
        out[d]["quotes"] = {
            item["sku"]: item["amount"]
            for item in map(json.loads, page["cart.jsonl"].splitlines())
        }
    return out


def response(pages, route):
    empty, day, which = route.split("/")
    need(empty == "")
    page = pages[int(day)]
    if which in FILES:
        return page[which]
    label, items = which.split("?items=")
    need(label == "quotes")
    keys = items.split(",")
    need(keys == sorted(set(keys)) and set(keys) <= set(exp.SKUS))
    return b.lines(
        {"sku": k, "amount": page["quotes"][k]} for k in keys if k in page["quotes"]
    )


def account(counter, path, body):
    kind = "quotes" if "?" in path else "pages"
    counter[kind] += 1
    counter["body"] += len(body)
    counter["requests"] += 1
    counter["paths"] += len(path)


class Origin(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = response(self.server.pages, self.path)
        headers = self.headers.as_bytes().replace(b"\n", b"\r\n")
        self.send_response_only(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        size = sum(map(len, self._headers_buffer)) + 2
        counts = self.server.counts
        account(counts, self.path, body)
        counts["http"] += len(self.raw_requestline) + len(headers) + len(body) + size
        self.end_headers()
        self.wfile.write(body)


def per_agent(pages, agents):
    actual = set()
    all_happen = set()
    before = {}
    published = iter(pages)
    for j, f in enumerate(exp.frames()):
        now = exp.prices(f)
        if f["read"]:
            d = next(published)
            need(now == pages[d]["quotes"])
            prior = pages.get(d - 1, {}).get("quotes", {})
        for i, caps in enumerate(agents):
            for k, m in caps.items():
                if k not in now or now[k] > m:
                    continue
                if m < before.get(k, 0):
                    all_happen.add((i, j, k))
                if f["read"] and m < prior.get(k, 0):
                    actual.add((i, d, k, now[k]))
        before = now
    return actual, len(all_happen)


def decode(doc, kind, d):
    if kind == "windows.jsonl":
        return list(b.intervals(doc, "Lab", d))
    return [json.loads(r) for r in doc.splitlines()]


def select(rows, kind, caps, prev, d):
    if kind == "windows.jsonl":
        return {r["sku"]: r["amount"] for r in b.choose(rows, caps, d - 1, {})}
    return {
        r["sku"]: r["amount"]
        for r in rows
        if r["sku"] in caps
        and r["amount"] <= caps[r["sku"]] < r.get("previous", prev.get(r["sku"], 0))
    }


def trial(agents, pages, kind, group, read):
    got = set()
    days = sorted(pages)
    old = [{} for _ in agents]
    bundles = len(agents) if group == "separate" else int(group[-1])
    for d in days:
        for j in range(min(len(agents), bundles)):
            file = "prices.jsonl" if d == days[0] else kind
            rows = decode(read(f"/{d}/{file}"), file, d)
            picks = {}
            for i in range(j, len(agents), bundles):
                if d != days[0]:
                    picks[i] = select(rows, file, agents[i], old[i], d)
                if file == "prices.jsonl":
                    old[i] = {r["sku"]: r["amount"] for r in rows}
            batches = (
                [picks]
                if group.startswith("both")
                else [{i: opts} for i, opts in picks.items()]
            )
            for batch in batches:
                keys = sorted({k for items in batch.values() for k in items})
                if not keys:
                    continue
                reply = read(f"/{d}/quotes?items=" + ",".join(keys))
                values = {
                    r["sku"]: r["amount"] for r in map(json.loads, reply.splitlines())
                }
                for i, items in batch.items():
                    for k, amount in items.items():
                        need(values[k] == amount)
                        got.add((i, d, k, amount))
    return got


def run(pages, server=None):
    book = {}
    link = None
    if server:
        host, port = server.server_address
        link = http.client.HTTPConnection(host, port, timeout=5)
        link.connect()
        link.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    try:
        for n in (1, 10, 100):
            agents = watches()[:n]
            actual, opportunities = per_agent(pages, agents)
            record = {"eligible": opportunities, "found": len(actual), "trials": {}}
            book[str(n)] = record
            for kind in FILES:
                record["trials"][kind] = {}
                for group in GROUPS:
                    counts = Counter()
                    if server:
                        server.counts = counts

                    def read(path, counts=counts):
                        if link:
                            link.request(
                                "GET",
                                path,
                                headers={
                                    "Host": "shop.invalid",
                                    "Accept-Encoding": "identity",
                                },
                            )
                            reply = link.getresponse()
                            need(reply.status == 200)
                            return reply.read()
                        body = response(pages, path)
                        account(counts, path, body)
                        # Request and response with explicit fixed Host and Content-Length.
                        counts["http"] += len(
                            (
                                "GET "
                                + path
                                + " HTTP/1.1\r\nHost: shop.invalid\r\nAccept-Encoding: identity\r\n\r\n"
                                + "HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nContent-Length: "
                                + str(len(body))
                                + "\r\nCache-Control: no-store\r\n\r\n"
                            ).encode()
                        ) + len(body)
                        return body

                    need(trial(agents, pages, kind, group, read) == actual)
                    record["trials"][kind][group] = counts
        return book
    finally:
        if link:
            link.close()


def measure():
    with HTTPServer(("127.0.0.1", 0), Origin) as server:
        server.pages = archive()
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            return run(server.pages, server)
        finally:
            server.shutdown()
            t.join(5)


def sources():
    return {
        p.name: sha256(p.read_bytes()).hexdigest()
        for p in (PLAN, exp.WOO, Path(b.__file__))
    }


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    need(data["sources"] == sources() and data["book"] == run(archive()))
    return data["book"]


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    x = frozen()
    if sys.argv[1:]:
        need(x == measure())
    print(json.dumps(x["100"]))
