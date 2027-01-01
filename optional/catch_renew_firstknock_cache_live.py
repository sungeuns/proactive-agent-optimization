"""Local NGINX experiment for version hints replaced at subsecond intervals."""

import json
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/ow-firstknock-cache"
PLAN = ROOT / "research/catch-renew-firstknock-cache-plan.ko.md"
ENGINE = "nginx version: nginx/1.28.3 (Ubuntu)"
HASH = "89e04e5220b6ad65d8dbea5ff438ed12ab0117ae9a97d612f10e0d87540f4d24"
LOCAL = "127.0.0.1"
CAP = 110000
RUNS = 6
# (target ms within the trial, new price or read without publication)
SCHEDULE = (
    (80, 118000),
    (180, 105000),
    (280, 104000),
    (380, 118000),
    (480, 105000),
    (580, 104000),
    (680, 118000),
    (780, 105000),
    (1050, None),
    (1150, 118000),
    (1250, 105000),
    (1400, None),
    (2050, None),
    (2150, 118000),
    (3150, 105000),
    (3300, None),
)


@dataclass(frozen=True)
class Client:
    validators: str = ""
    lengths: int = 1
    skip: bool = False
    period: int = 0
    no_cache: bool = False


CLIENTS = {
    "body": Client(),
    "bodyNoCache": Client(no_cache=True),
    "etag": Client("e"),
    "time": Client("t"),
    "both": Client("et"),
    "bothNoCache": Client("et", no_cache=True),
    "force4": Client("e", period=4),
    "pad2": Client("e", 2),
    "pad2Both": Client("et", 2),
    "pad8": Client("e", 8),
    "pad8Both": Client("et", 8),
    "skipBody": Client(skip=True),
    "skipEtag": Client("e", skip=True),
    "skipPad2": Client("e", 2, True),
    "skipPad8": Client("e", 8, True),
}


def need(ok):
    if not ok:
        raise ValueError("Unexpected FirstKnock cache observation")


def digest(raw):
    return sha256(raw).hexdigest()


def now():
    return time.time_ns() // 1000


def wait(at):
    while (t := at - now()) > 0:
        time.sleep(t / 1e6)


def config(port):
    return f"""daemon off;
master_process off;
pid lab.pid;
error_log error.log warn;
events {{ worker_connections 64; }}
http {{
  access_log off;
  client_body_temp_path client;
  scgi_temp_path scgi;
  uwsgi_temp_path uwsgi;
  fastcgi_temp_path fastcgi;
  proxy_temp_path tmp;
  server {{
    listen {LOCAL}:{port};
    root public;
    location = /ready {{ return 200 'ready'; }}
    location = /1.dat {{ }}
    location = /2.dat {{ }}
    location = /8.dat {{ }}
    location / {{ return 404; }}
  }}
}}
"""


def sources():
    return {
        "engine": ENGINE,
        "binary": HASH,
        "config": digest(config(1).encode()),
        "live": digest(Path(__file__).read_bytes()),
        "plan": digest(PLAN.read_bytes()),
    }


def body(seq, price, pad):
    return f'[{seq},"OW-D",{price}]'.encode() + b" " * (seq % pad) + b"\n"


def post(folder, seq, price, pad):
    target = folder / f"{pad}.dat"
    tmp = folder / "next"
    raw = body(seq, price, pad)
    tmp.write_bytes(raw)
    tmp.replace(target)
    st = target.stat()
    need(st.st_size == len(raw) and target.read_bytes() == raw)
    return [now(), st.st_mtime_ns, len(raw), digest(raw)]


def request(c, slot, headers):
    out = [f"GET /{c.lengths}.dat HTTP/1.1", f"Host: {LOCAL}"]
    if c.no_cache:
        out.append("Cache-Control: no-cache")
    if headers and not (c.period and slot % c.period == 0):
        if "e" in c.validators:
            out.append("If-None-Match: " + headers["etag"])
        if "t" in c.validators:
            out.append("If-Modified-Since: " + headers["last-modified"])
    return ("\r\n".join(out) + "\r\n\r\n").encode()


def parse(raw):
    status, *pairs = raw.decode().split("\r\n")
    code = int(status.split()[1])
    need(
        code in (200, 304) and status.startswith("HTTP/1.1 ") and pairs[-2:] == ["", ""]
    )
    headers = {}
    for pair in pairs[:-2]:
        k, v = pair.split(": ", 1)
        need(k.lower() not in headers)
        headers[k.lower()] = v
    return code, headers


def order(run, slot):
    names = list(CLIENTS)
    if run % 2:
        names.reverse()
    start = (slot + run * 4) % len(names)
    return [
        k for k in names[start:] + names[:start] if not (CLIENTS[k].skip and slot == 1)
    ]


def trial(run, folder, conn, fp):
    epoch = (now() // 1_000_000 + 1) * 1_000_000
    seq = 100
    steps = []
    last = {}
    for slot, (ms, price) in enumerate(SCHEDULE):
        wait(epoch + ms * 1000)
        records = {}
        if price is not None:
            seq += 1
            records = {str(i): post(folder, seq, price, i) for i in (1, 2, 8)}
        gets = {}
        for name in order(run, slot):
            start = now()
            req = request(CLIENTS[name], slot, last.get(name))
            conn.sendall(req)
            lines = []
            for _ in range(32):
                line = fp.readline(1024)
                need(line.endswith(b"\r\n"))
                lines.append(line)
                if line == b"\r\n":
                    break
            raw = b"".join(lines)
            code, headers = parse(raw)
            n = int(headers["content-length"]) if code == 200 else 0
            need(0 <= n < 128)
            data = fp.read(n)
            end = now()
            need(len(data) == n and headers["connection"] == "keep-alive")
            if code == 200:
                last[name] = headers
            gets[name] = [start, end, req.decode(), raw.decode(), data.decode()]
        steps.append({"publish": records, "get": gets})
    print(
        "pass",
        run,
        [
            (r["get"]["etag"][3].split()[1], r["get"]["pad2"][3].split()[1])
            for r in steps
        ],
        file=sys.stderr,
        flush=True,
    )
    return {"epoch": epoch, "steps": steps}


def measure(binary):
    binary = binary.resolve(strict=True)
    need(digest(binary.read_bytes()) == HASH)
    need(
        subprocess.run(
            [binary, "-v"], capture_output=True, text=True, check=True, timeout=5
        ).stderr.strip()
        == ENGINE
    )
    doc = {"sources": sources(), "python": sys.version.split()[0], "runs": []}
    with tempfile.TemporaryDirectory(dir=WORK) as td:
        folder = Path(td) / "public"
        folder.mkdir()
        with socket.socket() as sock:
            sock.bind((LOCAL, 0))
            port = sock.getsockname()[1]
        Path(td, "lab.conf").write_text(config(port))
        proc = subprocess.Popen(
            [binary, "-p", td + "/", "-e", "stderr", "-c", "lab.conf"]
        )
        try:
            for _ in range(100):
                need(proc.poll() is None)
                try:
                    with socket.create_connection((LOCAL, port), timeout=2) as probe:
                        probe.sendall(
                            b"GET /ready HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
                        )
                        need(b"200 OK" in probe.recv(1024))
                    break
                except ConnectionRefusedError:
                    time.sleep(0.02)
            else:
                raise RuntimeError("NGINX unavailable")
            for run in range(RUNS):
                with (
                    socket.create_connection((LOCAL, port), timeout=3) as conn,
                    conn.makefile("rb") as fp,
                ):
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    doc["runs"].append(trial(run, folder, conn, fp))
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    need(doc["sources"] == sources())
    return doc


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Supply the pinned local NGINX binary")
    WORK.mkdir(exist_ok=True, parents=True)
    raw = (
        json.dumps(measure(Path(sys.argv[1])), separators=(",", ":")) + "\n"
    ).encode()
    dest = WORK / (digest(raw) + ".json")
    dest.write_bytes(raw)
    print(dest.relative_to(ROOT))
