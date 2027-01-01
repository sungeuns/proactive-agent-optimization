"""One week of private price reviews over real loopback HTTP/1.1 or an offline replay.

A compact experimental journal assumes a trusted opening, stable goods and
order. A content tag alone does not authenticate a publisher or establish
which history is latest. No cart, consent, notification or order is modeled.
"""

import argparse
import gzip
import json
import re
import socket
from collections import Counter
from contextlib import contextmanager
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from tools.sale_times import unique

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

STEM = "lantern-latch-pulse-gap-http"
PLAN = ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "943359eaf37b72fa9c58b7ce112131225a316536ffd2fd39fda27bf3be071921"
PIN = "cd798767ad9c396ecc96f2a6aea561882c1ae12ab68e073d86824bd2099c7e95"
CAPS = (98000, 100000, 101000)
OPENING = tuple(102000 if i % 2 else 99000 for i in range(20))
ALL = tuple(60 * h for h in range(169))
VISITS = tuple(t for t in ALL if t // 60 not in range(73, 97))
PATHS = {
    "current_html": "/current.html",
    "history_html": "/history.html",
    "journal_json": "/events.jsonl",
}
MODES = (*PATHS, *(f"{k}_always" for k in PATHS), "identity_json", "range_json")
HEADER = (
    '<!doctype html><html lang="ko"><meta charset="utf-8"><title>주간 가격표</title>'
)
COLUMNS = "<table><tr><th>상품</th><th>배송 포함 원</th></tr>"
CHANGES = "<h2>변경</h2><table><tr><th>순번</th><th>분</th><th>상품</th><th>이전 원</th><th>이후 원</th></tr>"


def events():
    plan = {
        0: ((10, 102), (30, 99)),
        1: ((120, 98), (180, 102)),
        3: ((230, 97), (240, 102)),
        4: ((370, 101), (375, 99), (380, 102), (390, 99)),
        5: ((750, 100), (780, 98), (840, 102)),
        6: ((1205, 97), (1320, 99)),
    }
    edits = [
        (d * 1440 + t, (2 * d + i) % 18, v * 1000)
        for d in range(7)
        for i, changes in plan.items()
        for t, v in changes
    ]
    edits.extend(
        [
            (3 * 1440 + 122, 18, 102000),
            (3 * 1440 + 1020, 18, 99000),
            (3 * 1440 + 1320, 19, 98000),
            (4 * 1440 + 65, 19, 102000),
        ]
    )
    previous = list(OPENING)
    for seq, (at, i, v) in enumerate(sorted(edits), 1):
        need(v != previous[i])
        yield seq, at, i, previous[i], v
        previous[i] = v


def advance(before, rows, offset, previous_at, until):
    board = list(before)
    for n, row in enumerate(rows, offset + 1):
        need(len(row) == 5 and all(type(v) is int for v in row))
        seq, at, i, old, new = row
        need(seq == n and 0 < at <= until and previous_at <= at and 0 <= i < len(board))
        need(board[i] == old and new > 0 and old != new)
        previous_at = at
        board[i] = new
    return tuple(board)


def table(prices):
    return (
        COLUMNS
        + "".join(
            f"<tr><td>SKU{i:02}</td><td>{v:,}</td></tr>" for i, v in enumerate(prices)
        )
        + "</table>"
    )


def render(kind, board, rows):
    if kind == "journal_json":
        return canonical(["week-1", *OPENING]) + b"".join(
            canonical(row) for row in rows
        )
    doc = HEADER + "<h1>지금</h1>" + table(board)
    if kind == "history_html":
        doc += "<h2>시작</h2>" + table(OPENING) + CHANGES
        doc += (
            "".join(
                f"<tr><td>{n}</td><td>{at}</td><td>SKU{i:02}</td><td>{x:,}</td><td>{y:,}</td></tr>"
                for n, at, i, x, y in rows
            )
            + "</table>"
        )
    else:
        need(kind == "current_html")
    return (doc + "</html>").encode()


def parse(kind, raw):
    if kind == "journal_json":
        lines = raw.splitlines()
        need(lines and json.loads(lines[0]) == ["week-1", *OPENING])
        rows = tuple(tuple(json.loads(line)) for line in lines[1:])
        need(render(kind, None, rows) == raw)
        return None, rows
    text = raw.decode()
    current = text.partition("</table>")[0]
    prices = tuple(
        int(x.replace(",", ""))
        for x in re.findall(r"<tr><td>SKU[0-9]{2}</td><td>([0-9,]+)</td></tr>", current)
    )
    need(len(prices) == len(OPENING) and all(v > 0 for v in prices))
    cells = re.findall(
        r"<tr><td>([0-9]+)</td><td>([0-9]+)</td><td>SKU([0-9]{2})</td><td>([0-9,]+)</td><td>([0-9,]+)</td></tr>",
        text,
    )
    rows = tuple(tuple(int(v.replace(",", "")) for v in row) for row in cells)
    need(render(kind, prices, rows) == raw)
    return prices, rows


def profile(mode):
    need(mode in MODES)
    kind = mode.removesuffix("_always")
    identity = kind in ("identity_json", "range_json")
    return ("journal_json" if identity else kind), ("identity" if identity else "gzip")


def request(mode, tag, length):
    kind, encoding = profile(mode)
    lines = [
        f"GET {PATHS[kind]} HTTP/1.1",
        "Host: offerwatch.invalid",
        "User-Agent: WatchLab/1",
        "Accept-Encoding: " + encoding,
    ]
    if tag and not mode.endswith("_always"):
        lines.append("If-None-Match: " + tag)
        if mode == "range_json":
            lines.append(f"Range: bytes={length}-")
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def etag(data):
    return '"' + digest(data) + '"'


def reply(kind, minute, entity, headers):
    encoding = headers["Accept-Encoding"]
    ranged = kind == "journal_json" and encoding == "identity"
    data = (
        gzip.compress(entity, compresslevel=6, mtime=0)
        if encoding == "gzip"
        else entity
    )
    tag = etag(data)
    lines = [
        "Date: " + formatdate(1735689600 + 60 * minute, usegmt=True),
        "Cache-Control: public, no-cache",
        "Vary: Accept-Encoding",
        "ETag: " + tag,
    ]
    if headers.get("If-None-Match") == tag:
        status = "304 Not Modified"
        data = b""
    else:
        status = "200 OK"
        if ranged:
            lines.append("Accept-Ranges: bytes")
        if "Range" in headers:
            match = re.fullmatch(r"bytes=([0-9]+)-", headers["Range"])
            need(ranged and match)
            start = int(match[1])
            need(0 < start < len(data))
            status = "206 Partial Content"
            lines.append(f"Content-Range: bytes {start}-{len(data) - 1}/{len(data)}")
            data = data[start:]
        mime = (
            "application/x-ndjson"
            if kind == "journal_json"
            else "text/html; charset=utf-8"
        )
        lines.extend(["Content-Type: " + mime, f"Content-Length: {len(data)}"])
        if encoding == "gzip":
            lines.append("Content-Encoding: gzip")
    header = ("HTTP/1.1 " + status + "\r\n" + "\r\n".join(lines) + "\r\n\r\n").encode()
    return header, data


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def do_GET(self):
        packet, kind, minute, entity = self.server.fixture
        need(self.client_address[0] == "127.0.0.1" and self.path == PATHS[kind])
        actual = (
            self.raw_requestline
            + b"".join(f"{k}: {v}\r\n".encode() for k, v in self.headers.raw_items())
            + b"\r\n"
        )
        need(packet == actual)
        header, data = reply(kind, minute, entity, self.headers)
        self.wfile.write(header + data)


def fields(raw):
    return dict(line.split(": ", 1) for line in raw.decode().split("\r\n")[1:] if line)


def offline(packet, kind, minute, entity):
    return reply(kind, minute, entity, fields(packet))


@contextmanager
def loopback():
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            with (
                socket.create_connection(server.server_address, timeout=6) as conn,
                conn.makefile("rb") as stream,
            ):

                def send(packet, kind, minute, entity):
                    server.fixture = packet, kind, minute, entity
                    conn.sendall(packet)
                    header = bytearray()
                    while True:
                        line = stream.readline(4096)
                        need(line.endswith(b"\r\n") and len(header) < 8192)
                        header.extend(line)
                        if line == b"\r\n":
                            break
                    size = int(fields(header).get("Content-Length", "0"))
                    data = stream.read(size)
                    need(len(data) == size)
                    return bytes(header), data

                yield send
        finally:
            server.shutdown()
            thread.join()


def receive(mode, old_tag, old, header, data):
    kind, encoding = profile(mode)
    status = int(header.split(b" ", 2)[1])
    meta = fields(header)
    tag = meta["ETag"]
    if status == 304:
        need(old_tag == tag and old and not data and not mode.endswith("_always"))
        return status, tag, old
    need(int(meta["Content-Length"]) == len(data))
    need(meta.get("Content-Encoding", "identity") == encoding)
    need(status in (200, 206))
    if status == 206:
        need(mode == "range_json" and old)
        end = len(old) + len(data)
        need(meta["Content-Range"] == f"bytes {len(old)}-{end - 1}/{end}")
        data = old + data
    need(etag(data) == tag)
    raw = gzip.decompress(data) if encoding == "gzip" else data
    if old and kind == "journal_json":
        need(raw.startswith(old))
    return status, tag, raw


def oracle(rows, cap):
    """First available visit for each newly opened interval, excluding registration."""
    open_at = {}
    spans = {}
    for _, at, i, x, y in rows:
        if x > cap >= y:
            open_at[i] = at
        elif y > cap and i in open_at:
            spans[i, open_at.pop(i)] = at
    spans.update({(i, start): ALL[-1] + 1 for i, start in open_at.items()})
    arrivals = {}
    counts = Counter(
        episodes=len(spans),
        reachable=0,
        unreachable=0,
        blackout=0,
        vanished=0,
        catchup=0,
    )
    for (i, start), end in spans.items():
        at = next((t for t in VISITS if start <= t < end), None)
        if at is None:
            counts["unreachable"] += 1
            counts[
                "blackout" if any(start <= t < end for t in ALL) else "vanished"
            ] += 1
        else:
            arrivals.setdefault(at, {})[i] = start
            counts["reachable"] += 1
            counts["catchup"] += at == 97 * 60
    return arrivals, counts


def detect(cap, before, now, changes):
    if changes is None:
        return {
            i: None
            for i, (x, y) in enumerate(zip(before, now, strict=True))
            if y <= cap < x
        }
    pending = {}
    for _, at, i, x, y in changes:
        if y > cap:
            pending.pop(i, None)
        elif x > cap:
            pending[i] = at
    return pending


def study(send, mode, rows, arrivals):
    kind, _ = profile(mode)
    cost = Counter(
        requests=0,
        full=0,
        cached=0,
        partial=0,
        request_bytes=0,
        response_headers=0,
        body=0,
        total=0,
        initial=0,
        catchup_bytes=0,
        hidden_roundtrips=0,
        cached_roundtrips=0,
    )
    scores = {
        cap: Counter(
            found=0, missed_live=0, wrong=0, duplicates=0, catchup=0, first_hour=0
        )
        for cap in CAPS
    }
    seen = {cap: set() for cap in CAPS}
    tag, old, history, board = None, b"", (), OPENING
    consumed = 0
    for minute in VISITS:
        changes = tuple(row for row in rows if row[1] <= minute)
        current = advance(OPENING, changes, 0, 0, minute)
        entity = render(kind, current, changes)
        packet = request(mode, tag, len(old))
        header, data = send(packet, kind, minute, entity)
        status, tag, raw = receive(mode, tag, old, header, data)
        need(raw == entity)
        size = len(packet) + len(header) + len(data)
        roundtrip = current == board and len(changes) > consumed
        cost.update(
            requests=1,
            full=int(status == 200),
            cached=int(status == 304),
            partial=int(status == 206),
            request_bytes=len(packet),
            response_headers=len(header),
            body=len(data),
            total=size,
            initial=size if not minute else 0,
            catchup_bytes=size if minute == 97 * 60 else 0,
            hidden_roundtrips=int(roundtrip),
            cached_roundtrips=int(roundtrip and status == 304),
        )
        previous = board
        if status == 304:
            new_rows = ()
        else:
            totals, received = parse(kind, raw)
            need(received[: len(history)] == history)
            new_rows = received[len(history) :]
            if kind == "current_html":
                board = totals
            else:
                board = advance(
                    board,
                    new_rows,
                    len(history),
                    history[-1][1] if history else 0,
                    minute,
                )
                need(totals is None or totals == board)
                history = received
        need(board == current)
        if minute:
            for cap in CAPS:
                hit = detect(
                    cap, previous, board, None if kind == "current_html" else new_rows
                )
                expected = arrivals[cap].get(minute, {})
                found = set(hit) & set(expected)
                score = scores[cap]
                score["missed_live"] += len(expected.keys() - found)
                score["found"] += len(found)
                score["first_hour"] += len(found) if minute == 60 else 0
                score["catchup"] += len(found) if minute == 97 * 60 else 0
                for i, origin in hit.items():
                    if origin is not None and (i, origin) in seen[cap]:
                        score["duplicates"] += 1
                    elif i not in expected or (
                        origin is not None and origin != expected[i]
                    ):
                        score["wrong"] += 1
                    if i in expected:
                        seen[cap].add((i, expected[i]))
        old, consumed = raw, len(changes)
    return dict(cost) | {"scores": {str(k): v for k, v in scores.items()}}


def measure(send=offline):
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    rows = tuple(events())
    reference = {cap: oracle(rows, cap) for cap in CAPS}
    arrivals = {k: a for k, (a, _) in reference.items()}
    doc = {
        "plan": PLAN_SHA,
        "events": len(rows),
        "items": len(OPENING),
        "contacts": len(VISITS),
        "truth": {str(k): c for k, (_, c) in reference.items()},
        "arms": {k: study(send, k, rows, arrivals) for k in MODES},
    }
    check(doc)
    return doc


def check(doc):
    need(digest(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    exact([doc["items"], doc["events"], doc["contacts"]], [20, 109, 145])
    exact(sorted(doc["arms"]), sorted(MODES))
    exact(sorted(doc["truth"]), sorted(map(str, CAPS)))
    for cap, truth in doc["truth"].items():
        need(truth["episodes"] == truth["reachable"] + truth["unreachable"])
        need(truth["unreachable"] == truth["blackout"] + truth["vanished"])
        for mode, arm in doc["arms"].items():
            kind, _ = profile(mode)
            need(arm["requests"] == arm["full"] + arm["partial"] + arm["cached"] == 145)
            need(
                arm["total"]
                == arm["request_bytes"] + arm["response_headers"] + arm["body"]
            )
            need(arm["hidden_roundtrips"] > 0)
            if mode == "current_html":
                need(arm["cached_roundtrips"] == arm["hidden_roundtrips"])
            else:
                need(arm["cached_roundtrips"] == 0)
            if mode.endswith("_always"):
                need(arm["full"] == 145)
            if mode == "range_json":
                need(arm["full"] == 1 and arm["partial"] > 0)
            else:
                need(arm["partial"] == 0)
            score = arm["scores"][cap]
            need(score["found"] + score["missed_live"] == truth["reachable"])
            need(not (score["wrong"] or score["duplicates"]))
            need(kind == "current_html" or not score["missed_live"])
    for mode in PATHS:
        exact(doc["arms"][mode]["scores"], doc["arms"][mode + "_always"]["scores"])


def read():
    data = FILE.read_bytes()
    doc = json.loads(data, object_pairs_hook=unique)
    need(digest(data) == PIN and data == canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for flag in ("measure", "replay", "verify"):
        modes.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    if args.measure:
        need(FILE.resolve() == FILE and not FILE.exists())
        with loopback() as send:
            measured = measure(send)
        exact(measured, measure())
        raw = canonical(measured)
        with FILE.open("xb") as stream:
            stream.write(raw)
        print(len(raw), digest(raw))
    else:
        saved = read()
        if args.replay:
            with loopback() as send:
                exact(measure(send), saved)
        else:
            exact(measure(), saved)
        print("Verified 8 weekly transport profiles.")
