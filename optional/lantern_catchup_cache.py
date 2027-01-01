"""Audit a two-hop cache trace offline. Optional remeasurement uses only loopback."""

import argparse
import hashlib
import http.client
import json
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/lantern-catchup-cache.json"
PIN = "1eb26db435344a163f283f8a64452c3641e114765fc18dd31d9f11ca2ac537e0"
PLAN = ROOT / "research/lantern-catchup-cache-plan.ko.md"
FOLLOW_PLAN = PLAN.with_name("lantern-catchup-cache-follow-plan.ko.md")
HOST = "127.0.0.1"
VERSION = "nginx version: nginx/1.28.3 (Ubuntu)"
LISTS = [None, [], ["X"], [], ["A"], [], ["B"], []]
STEPS = [
    (0, "warm", 1),
    (250, "absent", 2),
    (500, "absent", 3),
    (750, "absent", 4),
    (2400, "return", 4),
    (2800, "retry", 4),
    (4800, "stable", 4),
    (7200, "outage", 5),
    (7600, "restore", 5),
    (7900, "short", 6),
    (8200, "absent", 7),
    (10500, "final", 7),
    (10900, "last", 7),
]
METHODS = (
    "full",
    "etag",
    "long",
    "request",
    "bypass",
    "short",
    "strict",
    "stale",
    "background",
)
REQUEST = ("request", "bypass")
FOLLOW = ("long", "reply", "zero", "forward", "switch")
DIRECT = ("full", "etag")
CONDITIONAL = (
    "etag",
    "long",
    "request",
    "bypass",
    "strict",
    "stale",
    "background",
    *FOLLOW[1:],
)


def check(ok):
    if not ok:
        raise ValueError("Unexpected cache evidence")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def entity(rev):
    return encode({"edition": rev, "sale": LISTS[rev]})


def tag(rev):
    return '"rev-' + str(rev) + '"' if rev else None


def cache_rule(mode, rev):
    return {
        "full": "no-store",
        "etag": "public, no-cache",
        "strict": "public, max-age=1, must-revalidate",
        "short": "public, max-age=1",
        "stale": "public, max-age=1",
        "background": "public, max-age=1, stale-while-revalidate=30",
        "reply": "public, no-cache",
        "zero": "public, max-age=0, must-revalidate",
        "forward": "public, no-cache",
        "switch": "public, max-age=30" if rev == 1 else "public, no-cache",
    }.get(mode, "public, max-age=30")


def config(front, back, modes=METHODS):
    options = {
        "bypass": """proxy_cache_bypass $http_cache_control;
            proxy_no_cache 1;
            proxy_set_header If-None-Match $http_if_none_match;""",
        "strict": "proxy_cache_revalidate on;",
        "stale": "proxy_cache_revalidate on; proxy_cache_use_stale http_503;",
        "background": "proxy_cache_revalidate on; proxy_cache_background_update on;",
        "forward": "proxy_set_header If-None-Match $http_if_none_match;",
    }
    locations = []
    for m in modes:
        if m not in DIRECT:
            locations.append(f"""
        location /{m}/ {{
            proxy_cache catalog;
            {options.get(m, "")}
            add_header X-Cache $upstream_cache_status always;
            proxy_pass http://{HOST}:{back};
        }}""")
    return f"""daemon off;
master_process off;
error_log stderr warn;
pid proxy.pid;
events {{ worker_connections 64; }}
http {{
    access_log off;
    client_body_temp_path client;
    scgi_temp_path scgi;
    uwsgi_temp_path uwsgi;
    fastcgi_temp_path fastcgi;
    proxy_temp_path tmp;
    proxy_cache_path cache keys_zone=catalog:2m use_temp_path=off;
    server {{
        listen {HOST}:{front};
        location = /ready {{ return 200 'ready'; }}
        {"".join(locations)}
        location / {{ return 404; }}
    }}
}}"""


class Origin(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        server = self.server
        mode = self.path.split("/")[1]
        check(self.path == f"/{mode}/{server.run}/offers" and mode in server.modes)
        check(not self.headers.get("Cookie") and not self.headers.get("Authorization"))
        _, phase, rev = STEPS[server.step]
        conditional = self.headers.get("If-None-Match")
        status = 503 if phase == "outage" else 304 if conditional == tag(rev) else 200
        body = entity(rev) if status == 200 else b""
        server.calls.append([server.step, mode, conditional, status, len(body)])
        self.send_response(status)
        self.send_header(
            "Cache-Control", "no-store" if status == 503 else cache_rule(mode, rev)
        )
        if status != 503:
            self.send_header("ETag", tag(rev))
        if status != 304:
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", "application/json")
        self.end_headers()
        if body:
            self.wfile.write(body)


def fetch(port, path, headers):
    conn = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        return (
            response.status,
            response.getheader("X-Cache", "DIRECT"),
            response.getheader("ETag"),
            response.read(),
        )
    finally:
        conn.close()


def experiment(front, server, run):
    server.run = run
    server.calls = []
    stored = {}
    trace = []
    epoch = time.monotonic()

    def ms():
        return int(1000 * (time.monotonic() - epoch))

    order = server.modes if run == 0 else server.modes[::-1]
    for i, (at, phase, rev) in enumerate(STEPS):
        time.sleep(max(0, at - ms()) / 1000)
        server.step = i
        step = [ms(), []]
        trace.append(step)
        if phase == "absent":
            continue
        for m in order:
            headers = {"Cache-Control": "no-cache"} if m in REQUEST else {}
            if m in stored:
                headers["If-None-Match"] = tag(stored[m])
            status, state, etag, body = fetch(
                server.server_port if m in DIRECT else front,
                f"/{m}/{run}/offers",
                headers,
            )
            if status == 304:
                check(m in stored and etag == tag(stored[m]) and not body)
                got = stored[m]
            elif status == 200:
                got = json.loads(body)["edition"]
                check(etag == tag(got) and body == entity(got))
            else:
                check(status == 503)
                got = None
            if got and m in CONDITIONAL:
                stored[m] = got
            step[1].append(
                [m, headers.get("If-None-Match"), state, status, got, len(body), ms()]
            )
    time.sleep(0.15)
    return {"steps": trace, "origin": server.calls}


def measure(binary, follow=False):
    binary = binary.resolve(strict=True)
    version = subprocess.run(
        [binary, "-v"], timeout=3, capture_output=True, text=True, check=True
    )
    with (
        tempfile.TemporaryDirectory(prefix="ow-catchup-") as temp,
        HTTPServer((HOST, 0), Origin) as server,
    ):
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            front = sock.getsockname()[1]
        server.modes = FOLLOW if follow else METHODS
        raw = config(front, server.server_port, server.modes)
        Path(temp, "lab.conf").write_text(raw)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        proc = subprocess.Popen(
            [binary, "-p", temp + "/", "-e", "stderr", "-c", "lab.conf"]
        )
        try:
            for _ in range(100):
                check(proc.poll() is None)
                try:
                    check(fetch(front, "/ready", {})[-1] == b"ready")
                    break
                except ConnectionRefusedError:
                    time.sleep(0.02)
            else:
                raise RuntimeError("Local proxy unavailable")
            return {
                "engine": version.stderr.strip(),
                "plan": digest((FOLLOW_PLAN if follow else PLAN).read_bytes()),
                "setup": digest(config(1, 2, server.modes).encode()),
                "binary": digest(binary.read_bytes()),
                "trials": [experiment(front, server, run) for run in range(2)],
            }
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            server.shutdown()
            worker.join(timeout=2)


def summary(rows, origin):
    editions = [r[4] for r in rows]
    truth = [rev for _, phase, rev in STEPS if phase != "absent"]
    check(len(truth) == len(editions) == 9)
    return {
        "edition": editions,
        "correct": sum(v == r for v, r in zip(editions, truth, strict=True)),
        "unavailable": editions.count(None),
        "first_A": editions[1] == 4,
        "retry_A": editions[2] == 4,
        "B": editions[6] == 6,
        "ended_A": sum(v == 4 for v in editions[4:]),
        "requests": len(origin),
        "origin_304": sum(r[3] == 304 for r in origin),
        "client_304": sum(r[3] == 304 for r in rows),
        "origin_bytes": sum(r[4] for r in origin),
        "client_bytes": sum(r[5] for r in rows),
    }


def audit(trial, run, modes):
    order = modes if run == 0 else modes[::-1]
    reached = {}
    for i, m, conditional, status, size in trial["origin"]:
        check(type(i) is int and 0 <= i < len(STEPS) and m in modes)
        _, phase, rev = STEPS[i]
        check(phase != "absent" and (i, m) not in reached)
        code = 503 if phase == "outage" else 304 if conditional == tag(rev) else 200
        check(status == code and size == (len(entity(rev)) if code == 200 else 0))
        reached[i, m] = (conditional, status)
    rows = {k: [] for k in modes}
    edge = {}
    stored = {}
    for i, (record, (goal, phase, rev)) in enumerate(
        zip(trial["steps"], STEPS, strict=True)
    ):
        start, events = record
        limit = STEPS[i + 1][0] if i + 1 < len(STEPS) else goal + 300
        check(type(start) is int and goal <= start < limit)
        check([r[0] for r in events] == ([] if phase == "absent" else list(order)))
        last = start
        for entry in events:
            m, conditional, state, code, got, size, end = entry
            check(type(end) is int and last <= end < limit)
            last = end
            check(conditional == tag(stored[m]) if m in stored else conditional is None)
            call = reached.get((i, m))
            check((state == "HIT") == (call is None))
            edge_copy = edge.get(m)
            if call:
                expected = None
                if m in ("etag", "bypass", "forward"):
                    expected = conditional
                elif m in ("strict", "stale", "background") and edge_copy:
                    expected = tag(edge_copy)
                check(call[0] == expected)
            if m in DIRECT:
                check(state == "DIRECT")
            elif m == "bypass":
                check(state == "BYPASS")
            elif m in ("reply", "zero", "forward"):
                check(state == "MISS")
            elif state == "STALE":
                check(
                    edge_copy
                    and (m == "background" or (m == "stale" and call[1] == 503))
                )
            elif state == "REVALIDATED":
                check(call[1] == 304 and rev == edge_copy)
            elif state == "HIT":
                check(edge_copy)
            elif state == "MISS":
                check(not edge_copy)
            else:
                check(state == "EXPIRED" and edge_copy and call[1] != 304)
            if state in ("STALE", "HIT"):
                check(got == edge_copy)
            elif call[1] == 503:
                check(got is None)
            else:
                check(got == rev)
            if code == 304:
                check(m in stored and got == stored[m] and size == 0)
            elif code == 503:
                check(phase == "outage" and got is None and size == 0)
            else:
                check(code == 200 and type(got) is int and size == len(entity(got)))
            if state in ("DIRECT", "BYPASS", "EXPIRED", "MISS", "REVALIDATED"):
                check(code == call[1])
            if call and call[1] == 200:
                edge[m] = rev
            if got and m in CONDITIONAL:
                stored[m] = got
            rows[m].append(entry)
    return {
        m: summary(rows[m], [r for r in trial["origin"] if r[1] == m]) for m in modes
    }


def verify(doc, follow):
    modes = FOLLOW if follow else METHODS
    check(doc["plan"] == digest((FOLLOW_PLAN if follow else PLAN).read_bytes()))
    check(doc["setup"] == digest(config(1, 2, modes).encode()))
    check(doc["engine"].startswith("nginx version: nginx/"))
    check(len(doc["trials"]) == 2)
    return [audit(t, run, modes) for run, t in enumerate(doc["trials"])]


def read():
    raw = FILE.read_bytes()
    check(digest(raw) == PIN)
    pair = json.loads(raw)
    check(
        encode(pair) + b"\n" == raw
        and len(pair) == 2
        and pair[0]["binary"] == pair[1]["binary"]
    )
    check(all(d["engine"] == VERSION for d in pair))
    return pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", type=Path)
    parser.add_argument("--save", type=Path)
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    if bool(args.nginx) != bool(args.save):
        parser.error("Specify both --nginx and a fresh --save path")
    if args.nginx:
        doc = measure(args.nginx, args.follow)
        reports = verify(doc, args.follow)
        with args.save.open("xb") as writer:
            writer.write(encode(doc) + b"\n")
        print(reports)
    else:
        if args.follow:
            parser.error("--follow is only needed for a new live measurement")
        for i, doc in enumerate(read()):
            first, second = verify(doc, bool(i))
            check(first == second)
            for mode, metrics in first.items():
                print("follow" if i else "initial", mode, metrics)


if __name__ == "__main__":
    main()
