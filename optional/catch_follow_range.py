"""Loopback HTTP/1.1 bytes for full, gzip and byte-range hourly journals."""

import argparse
import gzip
import json
from contextlib import closing, contextmanager
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import TCPServer
from threading import Thread

from .catch_follow_trial import CASES, samples
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, Client, digest, need

PLAN = ROOT / "research/catch-follow-range-plan.ko.md"
FILE = ROOT / "results/measured/catch-follow-range.json"
PLAN_SHA = "63d52da3dfcc9ff0dc6991d3ed1730c5ef20a6cc5d2f7eb306e5158fed16f0e9"
PIN = "0dfe681b83ddd3fc765b9061e841f2f0f8474d7c930f7e66343040644e1bef2b"
ARMS = ("full", "gzip", "range")
FAULTS = ("truncated", "history", "offset", "ignored")
HOST = "shop.test"


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "trial": digest(Path(__file__).with_name("catch_follow_trial.py").read_bytes()),
        "script": digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    timeout = 10

    def setup(self):
        super().setup()
        self.server.connections += 1

    def do_GET(self):
        path, raw, start, encoding, fault = self.server.fixture
        expected = f"bytes={start}-" if start else None
        if (
            self.path != path
            or self.request_version != "HTTP/1.1"
            or self.headers.get("Host") != HOST
            or self.headers.get("Accept-Encoding") != encoding
            or self.headers.get("Range") != expected
        ):
            self.close_connection = True
            return
        if fault == "ignored":
            start = 0
        payload = raw[start:]
        code = "206 Partial Content" if start else "200 OK"
        fields = [
            "HTTP/1.1 " + code,
            "Date: " + self.date_time_string(),
            "Content-Type: application/octet-stream",
            "Accept-Ranges: bytes",
            "Vary: Accept-Encoding",
            "X-Full-SHA256: " + digest(raw),
        ]
        if start:
            first = start + (fault == "offset")
            fields.append(f"Content-Range: bytes {first}-{len(raw) - 1}/{len(raw)}")
        if encoding == "gzip":
            payload = gzip.compress(payload, compresslevel=6, mtime=0)
            fields.append("Content-Encoding: gzip")
        fields.append(f"Content-Length: {len(payload)}")
        head = ("\r\n".join(fields) + "\r\n\r\n").encode("ascii")
        if fault == "truncated":
            payload = payload[:-1]
            self.close_connection = True
        self.server.headers_sent += len(head)
        self.wfile.write(head)
        self.wfile.write(payload)


@contextmanager
def loopback():
    with TCPServer(("127.0.0.1", 0), Handler) as server:
        server.connections = server.headers_sent = 0
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class Rejected(Exception):
    pass


def fetch(client, path, prior, trusted, encoding):
    """A suffix is provisional until the entire decoded file matches the manifest."""
    length, sha = trusted
    start = len(prior)
    headers = {"Host": HOST, "Accept-Encoding": encoding}
    if start:
        headers["Range"] = f"bytes={start}-"
    client.request("GET", path, headers=headers)
    with client.getresponse() as res:
        try:
            payload = res.read()
        except IncompleteRead as exc:
            raise Rejected("truncated") from exc
        if res.status != (206 if start else 200):
            raise Rejected("ignored")
        expected = f"bytes {start}-{length - 1}/{length}" if start else None
        if res.getheader("Content-Range") != expected:
            raise Rejected("offset")
        need(res.version == 11 and not res.will_close)
        need(res.getheader("Content-Encoding", "identity") == encoding)
        need(res.getheader("Content-Length") == str(len(payload)))
        need(res.getheader("X-Full-SHA256") == sha)
        body = gzip.decompress(payload) if encoding == "gzip" else payload
        copy = prior + body
        if len(copy) != length or digest(copy) != sha:
            raise Rejected("history")
        return copy, len(payload)


def request(server, client, arm, n, original, prior, fault=None):
    path = f"/journal/{n}.jsonl"
    encoding = "gzip" if arm == "gzip" else "identity"
    if arm != "range":
        prior = b""
    raw = original
    if fault == "history":
        raw = raw.replace(b'["BOOK",99000]', b'["BOOK",99001]', 1)
        need(raw != original and raw[len(prior) :] == original[len(prior) :])
    server.fixture = (path, raw, len(prior), encoding, fault)
    trusted = len(raw), digest(raw)
    return fetch(client, path, prior, trusted, encoding)


def transfer(server, lines, arm):
    started = server.connections
    headers = server.headers_sent
    copy = b""
    body = checked = 0
    with closing(Client(*server.server_address, timeout=10)) as client:
        for n in range(4, 169):
            original = b"\n".join(lines[:n]) + b"\n"
            copy, size = request(server, client, arm, n, original, copy)
            need(copy == original)
            body += size
            checked += 1
    response = server.headers_sent - headers
    return {
        "connections": server.connections - started,
        "verified": checked,
        "request_bytes": client.sent,
        "response_headers": response,
        "body_bytes": body,
        "total_bytes": client.sent + response + body,
    }


def failures(server, lines):
    prior = b"\n".join(lines[:-1]) + b"\n"
    original = prior + lines[-1] + b"\n"
    passed = []
    for fault in FAULTS:
        copy = prior
        with closing(Client(*server.server_address, timeout=10)) as client:
            try:
                copy, _ = request(server, client, "range", 168, original, copy, fault)
            except Rejected as exc:
                need(str(exc) == fault and copy == prior)
            else:
                raise ValueError("Invalid partial response accepted")
        with closing(Client(*server.server_address, timeout=10)) as client:
            copy, _ = request(server, client, "range", 168, original, copy)
            need(copy == original)
            passed.append(fault)
    return passed


def measure():
    data = {"sources": sources(), "samples": {}}
    with loopback() as server:
        for case in CASES:
            lines = samples(case)
            data["samples"][case] = {
                "sha": digest(b"\n".join(lines) + b"\n"),
                "arms": {arm: transfer(server, lines, arm) for arm in ARMS},
                "held_then_recovered": failures(server, lines),
            }
    return check(data)


def check(data):
    exact(data["sources"], sources())
    exact(sorted(data["samples"]), sorted(CASES))
    for case, item in data["samples"].items():
        lines = samples(case)
        raw = b"\n".join(lines) + b"\n"
        need(len(lines) == 168 and item["sha"] == digest(raw))
        exact(item["held_then_recovered"], list(FAULTS))
        arms = item["arms"]
        exact(sorted(arms), sorted(ARMS))
        for counts in arms.values():
            need(all(type(n) is int and n > 0 for n in counts.values()))
            need(counts["connections"] == 1 and counts["verified"] == 165)
            need(
                counts["total_bytes"]
                == counts["request_bytes"]
                + counts["response_headers"]
                + counts["body_bytes"]
            )
        full = sum((len(row) + 1) * min(165, 168 - i) for i, row in enumerate(lines))
        need(arms["full"]["body_bytes"] == full)
        need(arms["range"]["body_bytes"] == len(raw))
        need(arms["range"]["request_bytes"] > arms["full"]["request_bytes"])
        need(arms["range"]["response_headers"] > arms["full"]["response_headers"])
    return data


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as output:
            output.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            exact(measure(), doc)
    for case, item in doc["samples"].items():
        arms = item["arms"]
        for field in ("body_bytes", "total_bytes"):
            full, zipped, suffix = (arms[k][field] for k in ARMS)
            print(
                case,
                field,
                full,
                zipped,
                suffix,
                round(full / suffix, 2),
                round(zipped / suffix, 2),
            )
