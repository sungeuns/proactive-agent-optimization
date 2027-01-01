"""Compare NGINX access logs with fetch responses in a fresh Chromium profile."""

import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import catch_renew_firstknock_cache_live as lab

need = lab.need
PLAN = lab.ROOT / "research/catch-renew-firstknock-cache-browser-plan.ko.md"
CLIENT = Path(__file__).with_suffix(".cjs")
ARMS = {
    "default": ("default", ""),
    "noCache": ("no-cache", ""),
    "noStore": ("no-store", ""),
    "reload": ("reload", ""),
    "query": ("default", ""),
    "originNoStore": ("default", "add_header Cache-Control no-store always;"),
    "originNoCache": ("default", "add_header Cache-Control no-cache always;"),
    "originOff": ("default", "etag off; if_modified_since off;"),
}


def config(port):
    paths = [
        f"location = /{i}.dat {{ alias public/1.dat; access_log events.tsv hints; {extra} }}"
        for i, (_, extra) in enumerate(ARMS.values())
    ]
    return f"""daemon off;
master_process off;
pid lab.pid;
error_log error.log warn;
events {{ worker_connections 128; }}
http {{
  access_log off;
  log_format hints escape=none '$msec\\t$request_uri\\t$status\\t$request_length\\t$bytes_sent\\t$body_bytes_sent\\t$http_cache_control\\t$http_if_modified_since\\t$http_if_none_match\\t$sent_http_cache_control\\t$sent_http_last_modified\\t$sent_http_etag';
  client_body_temp_path client;
  scgi_temp_path scgi;
  uwsgi_temp_path uwsgi;
  fastcgi_temp_path fastcgi;
  proxy_temp_path tmp;
  server {{
    listen {lab.LOCAL}:{port};
    location = /ready {{ default_type text/html; return 200 'ready'; }}
    {" ".join(paths)}
    location / {{ return 404; }}
  }}
}}
"""


def sources():
    return lab.sources() | {
        "browserPlan": lab.digest(PLAN.read_bytes()),
        "browserLive": lab.digest(Path(__file__).read_bytes()),
        "browserConfig": lab.digest(config(1).encode()),
        "browserClient": lab.digest(CLIENT.read_bytes()),
    }


def jobs(run, slot):
    pairs = [
        [f"/{i}.dat?p={run}" + (f"&n={slot}" if k == "query" else ""), mode]
        for i, (k, (mode, _)) in enumerate(ARMS.items())
    ]
    if run % 2:
        pairs.reverse()
    n = (run + slot) % len(pairs)
    return pairs[n:] + pairs[:n]


def ask(client, **payload):
    client.stdin.write(json.dumps(payload) + "\n")
    client.stdin.flush()
    line = client.stdout.readline()
    need(line)
    return json.loads(line)


def trial(run, folder, client):
    need(ask(client, new=True) == {"ready": True})
    epoch = (lab.now() // 1_000_000 + 1) * 1_000_000
    seq = 100
    steps = []
    for slot, (ms, price) in enumerate(lab.SCHEDULE):
        lab.wait(epoch + ms * 1000)
        record = None
        if price is not None:
            seq += 1
            record = lab.post(folder, seq, price, 1)
        data = ask(client, jobs=jobs(run, slot))
        steps.append({"publish": record, **data})
    print("browser run", run, steps[-1]["calls"], file=sys.stderr, flush=True)
    return {"epoch": epoch, "steps": steps}


def measure(binary):
    binary = binary.resolve(strict=True)
    need(lab.digest(binary.read_bytes()) == lab.HASH)
    need(
        subprocess.run(
            [binary, "-v"], capture_output=True, text=True, check=True, timeout=5
        ).stderr.strip()
        == lab.ENGINE
    )
    doc = {"sources": sources(), "runs": []}
    with tempfile.TemporaryDirectory(dir=lab.WORK) as td:
        folder = Path(td) / "public"
        folder.mkdir()
        with socket.socket() as sock:
            sock.bind((lab.LOCAL, 0))
            port = sock.getsockname()[1]
        Path(td, "lab.conf").write_text(config(port))
        server = subprocess.Popen(
            [binary, "-p", td + "/", "-e", "stderr", "-c", "lab.conf"]
        )
        try:
            time.sleep(0.1)
            need(server.poll() is None)
            with subprocess.Popen(
                ["node", CLIENT, str(port)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ) as client:
                try:
                    doc["versions"] = json.loads(client.stdout.readline())
                    for run in range(lab.RUNS):
                        doc["runs"].append(trial(run, folder, client))
                    client.stdin.close()
                    need(client.wait(timeout=8) == 0)
                finally:
                    if client.poll() is None:
                        client.terminate()
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
        doc["access"] = [
            line.split("\t") for line in Path(td, "events.tsv").read_text().splitlines()
        ]
    need(doc["sources"] == sources())
    return doc


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Supply the pinned local NGINX binary")
    lab.WORK.mkdir(exist_ok=True, parents=True)
    raw = (
        json.dumps(measure(Path(sys.argv[1])), separators=(",", ":")) + "\n"
    ).encode()
    dest = lab.WORK / (lab.digest(raw) + ".json")
    dest.write_bytes(raw)
    print(dest.relative_to(lab.ROOT))
