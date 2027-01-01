"""Stream FirstPage timing traces through a private loopback-only NGINX instance."""

import base64
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "artifacts/ow-firstreturn-proxy"
PLAN = ROOT / "research/catch-renew-firstreturn-proxy-plan.ko.md"
FLOW = ROOT / "results/measured/catch-renew-firstpage-flow.json"
FLOW_PIN = "f44f50a8580ebcbf9a8d7f8223cf94bda62c9f593166ba104dd3575acaded29b"
HASH = "89e04e5220b6ad65d8dbea5ff438ed12ab0117ae9a97d612f10e0d87540f4d24"
ENGINE = "nginx version: nginx/1.28.3 (Ubuntu)"
LOCAL = "127.0.0.1"
OFF = "proxy_buffering off;"
COMPRESS = "gzip on; gzip_types application/x-ndjson; gzip_comp_level 6;"
# A negative flush setting triggers a timer, zero holds until response completion.
MODES = {
    "direct": (None, None),
    "default": ("", None),
    "off": (OFF, None),
    "header": ("", None),
    "ignored": ("proxy_ignore_headers X-Accel-Buffering;", None),
    "proxyGzip": (COMPRESS, None),
    "proxyGzipOffBuffer": (OFF + " " + COMPRESS, None),
    "directGzip": (None, 0),
    "directGzip1": (None, 1),
    "gzip1Default": ("", 1),
    "gzip": (OFF, 0),
    "gzip1": (OFF, 1),
    "gzip5": (OFF, 5),
    "gzip20": (OFF, 20),
    "timer20ms": (OFF, -20),
}


def need(ok):
    if not ok:
        raise ValueError("Unexpected FirstReturn transport state")


def digest(raw):
    return sha256(raw).hexdigest()


def config(front, back):
    paths = [
        f"location /{name}/ {{ {opt} proxy_pass http://{LOCAL}:{back}; }}"
        for name, (opt, _) in MODES.items()
        if opt is not None
    ]
    return f"""daemon off;
master_process off;
pid lab.pid;
error_log error.log warn;
events {{ worker_connections 256; }}
http {{
    access_log off;
    client_body_temp_path client;
    scgi_temp_path scgi;
    uwsgi_temp_path uwsgi;
    fastcgi_temp_path fastcgi;
    proxy_temp_path tmp;
    server {{
        listen {LOCAL}:{front};
        location = /ready {{ return 200 'ready'; }}
        {" ".join(paths)}
        location / {{ return 404; }}
    }}
}}
"""


def design():
    raw = FLOW.read_bytes()
    need(digest(raw) == FLOW_PIN)
    cases = [
        r for s in json.loads(raw)["stores"] for r in s["rows"] if r["state"] == "ok"
    ]
    for run in (0, 1):
        for row in cases[:: 1 if run == 0 else -1]:
            times = [(x - row["times"][0]) * 1000 for x in row["times"]]
            params = {
                "run": run,
                "shop": row["shop"],
                "rank": row["rank"],
                "lag": row["lag"],
            }
            yield params | {"cut": False}, times
            if row["rank"] in (21, 101) and row["lag"] == 120:
                yield params | {"cut": True}, times


def lines(rank):
    refs = [f"OW-X{i:03}" for i in range(1, 101)]
    refs.insert(rank - 1, "OW-D")
    return [f'[[{n},"{sku}",105000]]\n'.encode() for n, sku in enumerate(refs, 1)]


def sources():
    return {
        "plan": digest(PLAN.read_bytes()),
        "live": digest(Path(__file__).read_bytes()),
        "engine": ENGINE,
        "binary": HASH,
        "flow": FLOW_PIN,
        "conf": digest(config(1, 2).encode()),
    }


def now():
    return time.monotonic_ns() // 1000


def wait(at):
    while (t := at - now()) > 0:
        time.sleep(t / 1e6)


class Server(ThreadingHTTPServer):
    request_queue_size = 128


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def do_GET(self):
        s = self.server
        self.close_connection = True
        if self.path not in s.expected:
            self.send_error(404)
            return
        mode, offset = s.expected.pop(self.path)
        f = MODES[mode][1]
        codec = zlib.compressobj(6, wbits=31) if f is not None else None
        self.send_response_only(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        if codec:
            self.send_header("Content-Encoding", "gzip")
        if mode in ("header", "ignored"):
            self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        base = s.base
        payload = s.data
        publish, writes = [], []
        s.actions[mode] = [publish, writes]

        def chunk(buf):
            if buf:
                writes.append([now() - base, len(buf)])
                self.wfile.write(b"%x\r\n" % len(buf) + buf + b"\r\n")

        timer = None
        stop = 63 if s.cut else 101
        s.barrier.wait(timeout=8)
        epoch = s.epoch
        for i in range(offset, stop):
            due = epoch + s.schedule[i]
            if timer is not None and due >= timer:
                wait(timer)
                chunk(codec.flush(zlib.Z_SYNC_FLUSH))
                timer = None
            wait(due)
            publish.append(now() - base)
            if codec:
                buf = codec.compress(payload[i])
                if i == 100:
                    buf += codec.flush(zlib.Z_FINISH)
                elif f > 0 and (i + 1) % f == 0:
                    buf += codec.flush(zlib.Z_SYNC_FLUSH)
                elif f < 0 and timer is None:
                    timer = now() - f * 1000
                chunk(buf)
            else:
                chunk(payload[i])
        if not s.cut:
            self.wfile.write(b"0\r\n\r\n")


def get(port, path, base):
    with (
        socket.create_connection((LOCAL, port), timeout=12) as sock,
        sock.makefile("rb") as stream,
    ):
        sock.sendall(
            f"GET {path} HTTP/1.1\r\nHost: {LOCAL}\r\nAccept-Encoding: gzip\r\nConnection: close\r\n\r\n".encode()
        )
        status = stream.readline(512)
        need(status.startswith(b"HTTP/1.1 200 "))
        headers = {}
        size = len(status)
        while True:
            line = stream.readline(4096)
            size += len(line)
            need(line.endswith(b"\r\n") and size < 16384)
            if line == b"\r\n":
                break
            k, v = line.split(b":", 1)
            headers[k.lower()] = v.strip()
        need(headers.get(b"transfer-encoding") == b"chunked")
        coding = headers.get(b"content-encoding", b"identity").decode()
        need(coding in ("identity", "gzip"))
        codec = zlib.decompressobj(31) if coding == "gzip" else None
        body = bytearray()
        chunks = []
        seen = []
        frame = 0
        tail = b""
        done = False
        while True:
            raw = stream.readline(64)
            if not raw:
                break
            n = int(raw, 16)
            need(0 <= n <= 8192 and raw == b"%x\r\n" % n)
            buf = stream.read(n)
            need(len(buf) == n and stream.read(2) == b"\r\n")
            frame += len(raw) + n + 2
            if n == 0:
                done = True
                break
            chunks.append([now() - base, n])
            body.extend(buf)
            rows = (tail + (codec.decompress(buf) if codec else buf)).split(b"\n")
            tail = rows.pop()
            for line in rows:
                entry = json.loads(line)
                seen.append([entry[0][0], now() - base])
        return {
            "body": bytes(body),
            "chunks": chunks,
            "seen": seen,
            "complete": done,
            "coding": coding,
            "framed": frame,
            "headers": size,
            "finished": now() - base,
        }


def series(server, front, workers, archive, case, times, offsets=None):
    order = list(MODES)[:: 1 if not case["run"] else -1]
    s = server
    s.base = now()
    s.data = lines(case["rank"])
    s.schedule = times if offsets is None else [0] * 101
    s.cut = case["cut"] and offsets is None
    s.actions = {}
    s.barrier = threading.Barrier(len(order) + 1)
    offsets = offsets or dict.fromkeys(order, 0)
    s.expected = {f"/{k}/{offsets[k]}": (k, offsets[k]) for k in order}
    ps = {
        k: workers.submit(
            get,
            front if MODES[k][0] is not None else s.server_port,
            f"/{k}/{offsets[k]}",
            s.base,
        )
        for k in order
    }
    s.epoch = now() + 50_000
    s.barrier.wait(timeout=8)
    records = {}
    for k, p in ps.items():
        rec = p.result(timeout=15)
        body = rec.pop("body")
        key = digest(body)
        archive[key] = base64.b64encode(body).decode()
        publish, writes = s.actions[k]
        records[k] = rec | {
            "body": key,
            "publish": publish,
            "writes": writes,
            "offset": offsets[k],
        }
    need(not s.expected)
    return {"start": s.epoch - s.base, "records": records}


def measure(binary):
    binary = binary.resolve(strict=True)
    need(digest(binary.read_bytes()) == HASH)
    need(
        subprocess.run(
            [binary, "-v"], capture_output=True, text=True, timeout=5, check=True
        ).stderr.strip()
        == ENGINE
    )
    doc = {
        "sources": sources(),
        "python": sys.version.split()[0],
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "trials": [],
        "payloads": {},
    }
    with (
        tempfile.TemporaryDirectory(dir=HERE) as temp,
        Server((LOCAL, 0), Handler) as srv,
        ThreadPoolExecutor(len(MODES)) as pool,
    ):
        with socket.socket() as sock:
            sock.bind((LOCAL, 0))
            front = sock.getsockname()[1]
        Path(temp, "lab.conf").write_text(config(front, srv.server_port))
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        proc = subprocess.Popen(
            [binary, "-p", temp + "/", "-e", "stderr", "-c", "lab.conf"]
        )
        try:
            for _ in range(100):
                need(proc.poll() is None)
                try:
                    with socket.create_connection((LOCAL, front), timeout=1) as sock:
                        sock.sendall(
                            b"GET /ready HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
                        )
                        need(b"200 OK" in sock.recv(1024))
                    break
                except ConnectionRefusedError:
                    time.sleep(0.02)
            else:
                raise RuntimeError("NGINX unavailable")
            for case, times in design():
                data = series(srv, front, pool, doc["payloads"], case, times)
                row = case | {"origin": data}
                if case["cut"]:
                    offsets = {k: len(v["seen"]) for k, v in data["records"].items()}
                    row["retry"] = series(
                        srv, front, pool, doc["payloads"], case, times, offsets
                    )
                    print(case, offsets, flush=True)
                doc["trials"].append(row)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            srv.shutdown()
            thread.join(timeout=2)
    need(sources() == doc["sources"])
    return doc


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("supply the pinned local NGINX binary")
    HERE.mkdir(exist_ok=True, parents=True)
    raw = (
        json.dumps(measure(Path(sys.argv[1])), separators=(",", ":")) + "\n"
    ).encode()
    target = HERE / (digest(raw) + ".json")
    target.write_bytes(raw)
    print(target.relative_to(ROOT))
