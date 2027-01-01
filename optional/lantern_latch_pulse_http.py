"""Replay matched, synthetic seller histories over a private HTTP/1.1 loopback."""

import argparse
import gzip
import hashlib
import json
import re
import tempfile
from collections import Counter
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from tools import lantern_latch_pulse as p

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/lantern-latch-pulse-http.json"
PLAN = ROOT / "research/lantern-latch-pulse-http-plan.ko.md"
PLAN_SHA = "4c47aad0132dd6d1581029bf6b9e91ececfc56e4efd4af0073197e38713ede26"
PIN = "4089fc973d1ffa32f8a7df10b3c847e520d7f820d41afe5d9a41c18e5ef66f4d"
SIZES = (1, 10, 100, 1000)
MODES = ("item", "current_html", "current_json", "pulse_html", "pulse_json")
OFFLINE = {"daily": (), "gap": (4, 5, 10, 11)}
SERIES = "Coast"
CAP = 100000
PATHS = (
    (102, 99, 99, 101, 99, 99, 98, 102, 102, 99, 102, 102),
    (102, 102, 102, 99, 98, 98, 98, 102, 102, 102, 99, 99),
    (102, 99, 99, 98, 97, 97, 97, 99, 99, 98, 98, 98),
)
need = p.need


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def prices(size, dense, day):
    count = size if dense else (size + 99) // 100
    result = {}
    for n in range(size):
        sku = f"SKU{n:04d}"
        offset = int(digest(sku.encode())[:8], 16) % 900
        result[sku] = (PATHS[n % 3][day - 1] if n < count else 102) * 1000 + offset
    return result


def csv(board, day):
    stamp = f"2026-12-{day:02d}T00:00:00Z"
    text = ["id,price,shipping,availability,observed_at"]
    text.extend(
        f"{k},95000 KRW,KR:::{v - 95000} KRW,in_stock,{stamp}" for k, v in board.items()
    )
    return ("\n".join(text) + "\n").encode()


def table(prices):
    return (
        "<table><tr><th>상품</th><th>배송 포함 원</th></tr>"
        + "".join(
            f"<tr><td>{key}</td><td>{value:,}</td></tr>"
            for key, value in prices.items()
        )
        + "</table>"
    )


def render(doc, mode):
    if not mode.endswith("html"):
        return p.encode(doc)
    title = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>매장 가격표</title>'
    if mode == "current_html":
        return (title + table(doc)).encode()
    lines = [title, f"<h1>{doc['series']} 가격표 {doc['v']}</h1>"]
    seq, at, stamp = doc.get("head") or doc["base"]
    lines.append(f"<h2>기준 {seq} {at} {stamp}</h2>")
    if "head" in doc:
        lines.append(table(doc["prices"]))
    else:
        for seq, at, rows, stamp in doc["steps"]:
            lines.append(f"<h3>갱신 {seq} {at} {stamp}</h3>")
            lines.append(
                "<table><tr><th>상품</th><th>이전 원</th><th>현재 원</th></tr>"
            )
            lines.extend(
                f"<tr><td>{sku}</td><td>{old:,}</td><td>{new:,}</td></tr>"
                for sku, old, new in rows
            )
            lines.append("</table>")
    return "\n".join(lines).encode()


def decode(body, mode):
    if not mode.endswith("html"):
        return p.parse(body)
    text = body.decode()

    def amount(a):
        return int(a.replace(",", ""))

    prices = {
        k: amount(a)
        for k, a in re.findall(r"<tr><td>(SKU\d+)</td><td>([\d,]+)</td></tr>", text)
    }
    if mode == "current_html":
        result = prices
    else:
        series, ver = re.search(r"<h1>(\w+) 가격표 (\d+)</h1>", text).groups()
        result = {"series": series, "v": int(ver)}
        n, at, stamp = re.search(
            r"<h2>기준 (\d+) (\d+) ([a-f0-9]+)</h2>", text
        ).groups()
        head = [int(n), int(at), stamp]
        if prices:
            result.update(head=head, prices=prices)
        else:
            result.update(base=head, steps=[])
            for block in text.split("<h3>갱신 ")[1:]:
                n, at, stamp = block.split("</h3>")[0].split()
                rows = [
                    [k, amount(a), amount(b)]
                    for k, a, b in re.findall(
                        r"<tr><td>(SKU\d+)</td><td>([\d,]+)</td><td>([\d,]+)</td></tr>",
                        block,
                    )
                ]
                result["steps"].append([int(n), int(at), rows, stamp])
    need(render(result, mode) == body)
    return result


class Client(HTTPConnection):
    sent = 0

    def send(self, data):
        self.sent += len(data)
        super().send(data)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def do_GET(self):
        fixture = self.server.fixture
        if (
            not fixture
            or self.path != fixture["path"]
            or self.headers.get("Accept-Encoding") != "gzip"
        ):
            self.close_connection = True
            return
        body, tag = fixture["body"], fixture["tag"]
        cached = tag and self.headers.get("If-None-Match") == tag
        wire = b"" if cached else gzip.compress(body, compresslevel=6, mtime=0)
        lines = [
            "HTTP/1.1 304 Not Modified" if cached else "HTTP/1.1 200 OK",
            f"X-Revision: {fixture['day']}",
        ]
        if tag:
            lines.append("ETag: " + tag)
        if not cached:
            lines.extend(
                [
                    "Content-Type: " + fixture["type"],
                    "Content-Encoding: gzip",
                    f"Content-Length: {len(wire)}",
                ]
            )
        header = ("\r\n".join(lines) + "\r\n\r\n").encode()
        fixture["response"] = len(header)
        self.wfile.write(header + wire)


@contextmanager
def loopback():
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.fixture = None
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.04})
        thread.start()
        client = Client(*server.server_address, timeout=8)
        try:
            yield server, client
        finally:
            client.close()
            server.shutdown()
            thread.join()


def request(pair, doc, mode, path, day, cache, counts):
    server, client = pair
    body = render(doc, mode)
    tag = None if mode.startswith("pulse") else '"' + digest(body) + '"'
    server.fixture = {
        "body": body,
        "path": path,
        "tag": tag,
        "type": "text/html" if mode.endswith("html") else "application/json",
        "day": day,
    }
    old = cache.get(path)
    headers = {"Accept-Encoding": "gzip"}
    if old:
        headers["If-None-Match"] = old[0]
    previous = client.sent
    client.request("GET", path, headers=headers)
    res = client.getresponse()
    wire = res.read()
    need(res.getheader("X-Revision") == str(day) and res.getheader("ETag") == tag)
    if res.status == 304:
        need(old and old[0] == tag and not wire)
        got = old[1]
    else:
        need(res.status == 200 and res.getheader("Content-Encoding") == "gzip")
        got = decode(gzip.decompress(wire), mode)
        if tag:
            cache[path] = (tag, got)
    need(got == doc)
    req, resp = client.sent - previous, server.fixture["response"]
    counts.update(
        requests=1,
        cached=int(res.status == 304),
        request_bytes=req,
        response_headers=resp,
        gzip_bytes=len(wire),
        total_bytes=req + resp + len(wire),
    )
    return got


def fixtures(folder, size, dense):
    rows = []
    shop = folder / "shop"
    origins = {}
    for day in range(1, 13):
        board = prices(size, dense, day)
        p.publish(shop, SERIES, csv(board, day))
        for sku, value in board.items():
            if value > CAP:
                origins.pop(sku, None)
            else:
                origins.setdefault(sku, day)
        docs = {}
        for name, hidden in OFFLINE.items():
            if day not in hidden:
                previous = max((i for i in range(1, day) if i not in hidden), default=0)
                docs[name] = p.fetch(shop, previous)
        rows.append((board, origins.copy(), docs))
    return rows


def observe(rows, pair, folder, name, mode):
    path = folder / (name + "-" + mode)
    cache = {}
    all_opens = set()
    reachable = set()
    found = set()
    initial, updates = Counter(), Counter()
    scores = Counter(dict.fromkeys(("exact", "extra", "duplicates", "delayed"), 0))
    last = 0
    prev = {}
    for day, (board, truth, docs) in enumerate(rows, 1):
        all_opens.update(truth.items())
        if name not in docs:
            continue
        reachable.update(truth.items())
        counts = initial if day == 1 else updates
        if mode.startswith("pulse"):
            doc = request(
                pair, docs[name], mode, f"/changes?after={last}", day, cache, counts
            )
            if day == 1:
                answer = p.enroll(path, SERIES, dict.fromkeys(board, CAP), doc, day)
            else:
                answer = p.sync(path, doc, day)
            need(answer["may_display"] is False and answer["through"] == day)
            pending = answer["pending"]
            need(
                all(
                    t["through"] == day and t["total"] == board[k]
                    for k, t in pending.items()
                )
            )
            proposed = {k: t["origin"] for k, t in pending.items()}
            if proposed:
                need(p.ack(path, day)["pending"] == {})
        else:
            if mode == "item":
                current = {}
                for k, v in board.items():
                    current.update(
                        request(pair, {k: v}, mode, "/items/" + k, day, cache, counts)
                    )
            else:
                current = request(pair, board, mode, "/current", day, cache, counts)
            need(current == board)
            proposed = {
                k: day for k, v in current.items() if last and prev[k] > CAP >= v
            }
            prev = current
        for sku, origin in proposed.items():
            episode = (sku, truth.get(sku))
            if sku not in truth:
                scores.update(extra=1)
            elif episode in found:
                scores.update(duplicates=1)
            else:
                scores.update(
                    exact=int(truth[sku] == origin), delayed=int(truth[sku] < day)
                )
                found.add(episode)
        last = day
    scores.update(
        episodes=len(all_opens),
        eligible=len(reachable),
        expired=len(all_opens - reachable),
        discovered=len(found),
        missed=len(reachable - found),
    )
    return {
        "init": dict(initial),
        "updates": dict(updates),
        "total": dict(Counter({key: initial[key] + updates[key] for key in updates})),
        "scores": dict(scores),
    }


def measure():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    saved = []
    with loopback() as pair:
        for size in SIZES:
            for dense in (False, True):
                with tempfile.TemporaryDirectory() as tmp:
                    folder = Path(tmp)
                    rows = fixtures(folder, size, dense)
                    for name in OFFLINE:
                        arms = {
                            mode: observe(rows, pair, folder, name, mode)
                            for mode in MODES
                        }
                        saved.append(
                            {
                                "size": size,
                                "dense": dense,
                                "schedule": name,
                                "arms": arms,
                            }
                        )
    doc = {"plan": PLAN_SHA, "cases": saved}
    validate(doc)
    return doc


def validate(doc):
    need(doc["plan"] == PLAN_SHA == digest(PLAN.read_bytes()))
    expected = [
        (size, dense, name)
        for size in SIZES
        for dense in (False, True)
        for name in OFFLINE
    ]
    for case, (size, dense, name) in zip(doc["cases"], expected, strict=True):
        need(
            case["size"] == size and case["dense"] is dense and case["schedule"] == name
        )
        arms = case["arms"]
        need(set(arms) == set(MODES))
        count = size if dense else (size + 99) // 100
        a, b, c = [len(range(i, count, 3)) for i in range(3)]
        gap = name == "gap"
        for mode, data in arms.items():
            n = size if mode == "item" else 1
            need(
                data["init"]["requests"] == n
                and data["updates"]["requests"] == n * (11 - len(OFFLINE[name]))
            )
            for key in ("init", "updates", "total"):
                record = data[key]
                need(all(type(v) is int and v >= 0 for v in record.values()))
                need(record["cached"] <= record["requests"])
                need(
                    record["total_bytes"]
                    == record["request_bytes"]
                    + record["response_headers"]
                    + record["gzip_bytes"]
                )
            for key in data["total"]:
                need(data["total"][key] == data["updates"][key] + data["init"][key])
            pulse = mode.startswith("pulse")
            episodes = 3 * a + 2 * b + c
            lost = a if gap else 0
            missed = a if gap and not pulse else 0
            discovered = episodes - lost - missed
            delayed = (a - missed + 2 * b) if gap else 0
            need(
                data["scores"]
                == {
                    "episodes": episodes,
                    "eligible": episodes - lost,
                    "expired": lost,
                    "missed": missed,
                    "discovered": discovered,
                    "exact": discovered if pulse else discovered - delayed,
                    "delayed": delayed,
                    "extra": 0,
                    "duplicates": 0,
                }
            )


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw)
    need(raw == p.encode(doc) + b"\n")
    validate(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        need(saved == measure())
    for case in saved["cases"]:
        if case["size"] == 1000:
            print(
                case["dense"],
                case["schedule"],
                {
                    mode: (
                        r["total"]["requests"],
                        r["total"]["total_bytes"],
                        r["scores"]["discovered"],
                    )
                    for mode, r in case["arms"].items()
                },
            )
