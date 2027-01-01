"""Local HTTP/1.1 byte counts for the first sorted price group and day."""

import argparse
import gzip
import json
import zlib
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import TCPServer
from threading import Thread

from tools import lantern_latch_pulse_gap_window_overlap_run as run_format

from . import catch_pages_clock as clock
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, Client, digest, need

FILE = ROOT / "results/measured/catch-pages-http.json"
PLAN = "699f4164dfcf6c40edb6840c60b8e9c534f800079653d882db5e3a7cf09340a8"
PIN = "39796e5da4c0d460fb72451b1b53d506487ea67f781b5c375829906e79a2dc0e"
ARMS = ("json", "run", "pages")
MODES = ("get", "members", "dictionary")
CASES = ("steady", "resume")
BREAK = clock.CHECKS.index(12 * 3600)
COUNT = len(clock.CHECKS)


def sources():
    need(digest((ROOT / "research/catch-pages-http-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "parent": clock.PIN,
        "notice": clock.read()["sources"]["notice"],
        "replay": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "dependencies": {
            path.name: digest(path.read_bytes())
            for path in (
                Path(clock.pages.__file__),
                Path(run_format.__file__),
                ROOT / "optional/lantern_latch_pulse_http.py",
            )
        },
    }


def documents(month):
    meta, _ = clock.reference(month)
    first, offset, items = next(clock.inputs(month, meta))
    exact([first, offset, len(items)], [month, 0, 1000])
    base = int(
        datetime.fromisoformat(month + "-01").replace(tzinfo=timezone.utc).timestamp()
    )
    current = {}
    changes = defaultdict(list)
    for i, points in enumerate(items):
        sku = f"S{i:06d}"
        need(points[0][0] == 0)
        last = current[sku] = points[0][1]
        for t, value in points[1:]:
            if t >= clock.DAY:
                break
            if value != last:
                changes[t].append([sku, value])
                last = value
    ordered = deque(sorted(changes))
    history = deque(maxlen=4)
    bodies = {arm: [] for arm in ARMS}
    rebuilt = {}
    prior = busy = 0
    for stamp in clock.CHECKS:
        at = base + stamp
        edits = []
        while ordered and ordered[0] <= stamp:
            t = ordered.popleft()
            current.update(changes[t])
            edits.append([base + t, changes[t]])
        busy += bool(edits)
        history.append([at, current.copy()])
        bodies["json"].append(run_format.publish("json", "Shop", [history[-1]]))
        bodies["run"].append(run_format.publish("run", "Shop", list(history)))
        raw = (
            clock.pages.envelope("Shop", prior, at, edits)
            if prior
            else clock.pages.publish("Shop", [history[-1]])
        )
        start, rows = clock.pages.parse(raw, "Shop", at)
        need(start == prior)
        for _, changed in rows:
            rebuilt.update(changed)
        need(rebuilt == current)
        bodies["pages"].append(raw)
        prior = at
    need(not ordered)
    return bodies, {"busy": busy, "edits": sum(map(len, changes.values()))}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    timeout = 10

    def do_GET(self):
        path, live, pieces, counts = self.server.fixture
        if self.path != path or self.headers.get("Accept-Encoding") != "gzip":
            self.close_connection = True
            return
        lines = ["HTTP/1.1 200 OK", "Date: " + self.date_time_string()]
        if live:
            lines.extend(
                ["Content-Type: application/octet-stream", "Transfer-Encoding: chunked"]
            )
        else:
            need(len(pieces) == 1)
            lines.extend(
                [
                    "Content-Type: application/json",
                    "Content-Encoding: gzip",
                    f"Content-Length: {len(pieces[0])}",
                ]
            )
        head = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
        counts["response_headers"] += len(head)
        self.wfile.write(head)
        if not live:
            self.wfile.write(pieces[0])
            return
        # Application lengths survive proxies that change HTTP chunk boundaries.
        for piece in pieces:
            framed = len(piece).to_bytes(4, "big") + piece
            wire = f"{len(framed):x}\r\n".encode("ascii") + framed + b"\r\n"
            counts["chunk_bytes"] += len(wire) - len(framed)
            self.wfile.write(wire)
        counts["chunk_bytes"] += 5
        self.wfile.write(b"0\r\n\r\n")


def dictionary(rows):
    encoder = zlib.compressobj(level=6, wbits=31)
    for i, raw in enumerate(rows):
        # Make each checkpoint independently readable in time, using prior context.
        flush = zlib.Z_FINISH if i + 1 == len(rows) else zlib.Z_SYNC_FLUSH
        yield encoder.compress(raw) + encoder.flush(flush)


def exchange(server, client, path, mode, rows, pieces, counts):
    live = mode != "get"
    shared = mode == "dictionary"
    server.fixture = path, live, pieces, counts
    client.request(
        "GET",
        path,
        headers={
            "Accept-Encoding": "gzip",
            "Host": f"127.0.0.1:{server.server_address[1]:05d}",
        },
    )
    counts["requests"] += 1
    res = client.getresponse()
    need(res.status == 200 and res.version == 11 and res.chunked == live)
    if not live:
        need(
            res.getheader("Content-Encoding") == "gzip" and res.length == len(pieces[0])
        )
    decoder = zlib.decompressobj(wbits=31) if shared else None
    for raw, sent in zip(rows, pieces, strict=True):
        if live:
            prefix = res.read(4)
            need(len(prefix) == 4 and int.from_bytes(prefix, "big") == len(sent))
            counts["length_bytes"] += len(prefix)
        piece = res.read(len(sent))
        need(piece == sent)
        got = decoder.decompress(piece) if decoder else gzip.decompress(piece)
        need(got == raw)
        counts.update(records=1, raw=len(raw), compressed=len(piece))
    if decoder:
        need(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail)
    need(not res.read() and res.isclosed())


def spans(case, arm):
    if case == "steady":
        return [(0, COUNT)]
    # On reconnection a full snapshot client skips three old checkpoints.
    # A page reader first requests the missing chain, then the current page.
    return [(0, BREAK), (BREAK if arm == "pages" else BREAK + 3, COUNT)]


def trial(server, case, arm, mode, raw, compressed):
    counts = Counter(length_bytes=0, chunk_bytes=0)
    for lo, hi in spans(case, arm):
        client = Client(*server.server_address, timeout=10)
        try:
            client.connect()
            sock = client.sock
            counts["connections"] += 1
            for k in range(lo, hi) if mode == "get" else [lo]:
                end = k + 1 if mode == "get" else hi
                rows = raw[k:end]
                parts = (
                    list(dictionary(rows))
                    if mode == "dictionary"
                    else compressed[k:end]
                )
                exchange(
                    server,
                    client,
                    f"/{arm[0]}/{mode[0]}/{k:03d}",
                    mode,
                    rows,
                    parts,
                    counts,
                )
                need(client.sock is sock)
            counts["request_bytes"] += client.sent
        finally:
            client.close()
    counts["total_bytes"] = wire_total(counts)
    return dict(counts)


def wire_total(c):
    return (
        c["request_bytes"]
        + c["response_headers"]
        + c["chunk_bytes"]
        + c["length_bytes"]
        + c["compressed"]
    )


def run():
    doc = {"sources": sources(), "months": {}, "zlib": zlib.ZLIB_RUNTIME_VERSION}
    for month in clock.MONTHS:
        bodies, meta = documents(month)
        data = {case: {} for case in CASES}
        with TCPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                for arm, raw in bodies.items():
                    gz = [gzip.compress(b, compresslevel=6, mtime=0) for b in raw]
                    for case in CASES:
                        data[case][arm] = {
                            mode: trial(server, case, arm, mode, raw, gz)
                            for mode in MODES
                        }
            finally:
                server.shutdown()
                thread.join()
        doc["months"][month] = {**meta, **data}
    return check(doc)


def check(doc):
    exact(doc["sources"], sources())
    exact(sorted(doc["months"]), list(clock.MONTHS))
    exact([BREAK, COUNT], [144, 289])
    for d in doc["months"].values():
        need(0 < d["busy"] < COUNT and d["edits"] >= d["busy"])
        for case in CASES:
            exact(sorted(d[case]), sorted(ARMS))
            for arm, values in d[case].items():
                exact(sorted(values), sorted(MODES))
                n = sum(b - a for a, b in spans(case, arm))
                for mode, c in values.items():
                    need(all(type(v) is int and v >= 0 for v in c.values()))
                    need(
                        c["records"] == n and c["connections"] == len(spans(case, arm))
                    )
                    need(c["requests"] == (n if mode == "get" else c["connections"]))
                    need(c["request_bytes"] > 0 and c["response_headers"] > 0)
                    need(c["length_bytes"] == (0 if mode == "get" else 4 * n))
                    need(
                        c["chunk_bytes"] == 0
                        if mode == "get"
                        else c["chunk_bytes"] >= 5 * n
                    )
                    need(c["raw"] == values["get"]["raw"] and c["compressed"] > 0)
                    need(wire_total(c) == c["total_bytes"])
                exact(values["get"]["compressed"], values["members"]["compressed"])
        for mode in ("get", "members"):
            a, b = (d[case]["pages"][mode] for case in CASES)
            exact([a["raw"], a["compressed"]], [b["raw"], b["compressed"]])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    doc = read()
    if cli.parse_args().replay:
        exact(run(), doc)
    for month, d in doc["months"].items():
        for case in CASES:
            for mode in MODES:
                print(
                    month,
                    case,
                    mode,
                    *[d[case][arm][mode]["total_bytes"] for arm in ARMS],
                )
