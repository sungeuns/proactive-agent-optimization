"""Count one fresh TLS connection per visit, only on loopback."""

import argparse
import gzip
import http.client
import io
import json
import secrets
import select
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_sync as wire
from tools import offerwatch_catch_sync_client as client
from tools import offerwatch_catch_sync_lab as lab
from tools.sale_times import unique

from . import catch_source_transfer as source
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-sync-transfer-plan.ko.md"
FILE = ROOT / "results/measured/catch-sync-transfer.json"
PLAN_SHA = "dc47b0583ec478942651a9eb14dfc607c34034a740fc9f6083dca52553cffa7c"
PIN = "c592b61743fabe814701bff8cdc45ff2867725745934e1d850ab133c09eb33a6"
SELLER = source.seller
SERIES, N, START = source.SERIES, source.N, source.START
HOST = "127.0.0.1"
ARMS = ("latest", "full", "sync")
VISITS = {
    "A": (1, 1, 2, 3, 4, 4, 5, 6, 9, 9, 10, 11, 12, 13, 14, 15, 16, 16),
    "B": (1, 5, 6, 9, 9, 16),
    "C": (9, 9, 12, 16),
}
PHASES = ("first", "unchanged", "offline", "recover", "update")
FIELDS = ("sent", "received", "request_body", "response_body", "us", "handler_cpu_us")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        **{
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (
                wire,
                client,
                lab,
                source,
                SELLER,
                SELLER.feed,
                SELLER.pages,
                SELLER.wake.source,
                SELLER.wake.ring.follow,
            )
        },
    }


def events():
    for n in range(1, 17):
        for key, visits in VISITS.items():
            previous = max((v for v in visits if v < n and v != 6), default=0)
            for _ in range(visits.count(n)):
                phase = (
                    "first"
                    if not previous
                    else "offline"
                    if n == 6
                    else "unchanged"
                    if previous == n
                    else "recover"
                    if n == 9
                    else "update"
                )
                yield key, n, previous, phase
                previous = n


def request_for(prior, nonce):
    return SELLER.wake.encode(
        {
            "version": "OfferWatch-Sync-1",
            "profile": SELLER.PROFILE,
            "series": SERIES,
            "nonce": nonce,
            "offset": len(prior),
            "prefix": digest(prior),
        }
    )


def compressed(body):
    return gzip.compress(body, compresslevel=6, mtime=0)


def metrics(listener, service, worker, call):
    """Two sockets, one encrypted stream. No HTTP or TLS parsing at the counter."""
    service.done.clear()
    service.request = None
    start = time.monotonic_ns()
    result = worker.submit(call)
    sent = [0, 0]
    try:
        front, who = listener.accept()
    except TimeoutError:
        result.result()
        raise
    with front, socket.create_connection((HOST, service.port), timeout=10) as back:
        need(who[0] == HOST)
        pair = [front, back]
        for sock in pair:
            sock.settimeout(10)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        while True:
            ready = select.select(pair, [], [], 10)[0]
            need(ready)
            index = pair.index(ready[0])
            packet = pair[index].recv(65536)
            if not packet:
                break
            pair[1 - index].sendall(packet)
            sent[index] += len(packet)
    receipt = result.result(timeout=15)
    elapsed = (time.monotonic_ns() - start) // 1000
    need(service.done.wait(10))
    return receipt, {
        "sent": sent[0],
        "received": sent[1],
        "us": elapsed,
        "handler_cpu_us": service.cpu_us,
    }


class Service:
    """A common lab origin. Only the actual Sync WSGI adapter serves a Sync success."""

    def __init__(self, path):
        self.public = path
        self.app = wire.application(SERIES, path)
        self.nonces = set()
        self.done = threading.Event()

    def __call__(self, env, respond):
        # Exploratory CPU timing excludes the TLS exchange and HTTP body writes.
        start = time.thread_time_ns()
        try:
            return self.reply(env, respond)
        finally:
            self.cpu_us = (time.thread_time_ns() - start) // 1000
            self.done.set()

    def reply(self, env, respond):
        request = env["wsgi.input"].read(int(env.get("CONTENT_LENGTH") or 0))
        self.request = request
        if self.arm == "sync":
            nonce = json.loads(request)["nonce"]
            need(len(nonce) == 32 and nonce not in self.nonces)
            self.nonces.add(nonce)
            env["wsgi.input"] = io.BytesIO(request)
            if not self.offline:
                return self.app(env, respond)
        if self.offline:
            respond("503 Service Unavailable", [("Content-Length", "0")])
            return [b""]
        need(env["REQUEST_METHOD"] == "GET" and env["PATH_INFO"] == "/" + self.arm)
        payload = compressed(self.raw)
        tag = '"' + digest(payload) + '"'
        headers = [("ETag", tag), ("Cache-Control", "no-cache")]
        if env.get("HTTP_IF_NONE_MATCH") == tag:
            respond("304 Not Modified", headers)
            return [b""]
        headers += [
            ("Content-Encoding", "gzip"),
            ("Content-Type", "application/octet-stream"),
            ("Content-Length", str(len(payload))),
        ]
        respond("200 OK", headers)
        return [payload]


def get(folder, arm, port):
    """Independent controls. Persist the prior compressed representation across restarts."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(folder / "ca.pem"))
    target = folder / arm
    headers = {"Accept-Encoding": "gzip"}
    if target.exists():
        headers["If-None-Match"] = '"' + digest(target.read_bytes()) + '"'
    with closing(
        http.client.HTTPSConnection(HOST, port, context=ctx, timeout=10)
    ) as conn:
        conn.request("GET", "/" + arm, headers=headers)
        with conn.getresponse() as response:
            payload = response.read()
            tag = response.getheader("ETag")
            if response.status == 200:
                need(tag == '"' + digest(payload) + '"')
                body = gzip.decompress(payload)
                if arm == "full":
                    SELLER.wake.source.metadata(body, SERIES)
                else:
                    at, totals = json.loads(body)
                    need(at > 0 and len(totals) == N)
                target.write_bytes(payload)
            elif response.status == 304:
                need(not payload and tag == headers["If-None-Match"])
            else:
                need(response.status == 503 and not payload)
            return {
                "status": {200: "synced", 304: "unchanged", 503: "hold"}[
                    response.status
                ],
                "request_bytes": 0,
                "received_bytes": len(payload),
            }


def poll(folder, arm, port, restart=False):
    if restart:
        cmd = (
            "import sys,json,pathlib; from optional.catch_sync_transfer import poll; "
            "print(json.dumps(poll(pathlib.Path(sys.argv[1]),sys.argv[2],int(sys.argv[3]))))"
        )
        return json.loads(
            subprocess.check_output(
                [sys.executable, "-B", "-c", cmd, str(folder), arm, str(port)],
                cwd=ROOT,
                timeout=20,
            )
        )
    if arm != "sync":
        return get(folder, arm, port)
    try:
        return client.sync(folder, lab=True)
    except (ValueError, OSError, http.client.HTTPException):
        return {"status": "hold"}


def provision(origin, root, port):
    root.mkdir(mode=0o700)
    origin.trust(root)
    config = root / "trust.json"
    doc = json.loads(config.read_bytes())
    need(doc["origin"] == origin.origin)
    doc["origin"] = f"https://{HOST}:{port}"
    config.write_bytes(SELLER.wake.encode(doc))


def loaded(root, arm):
    target = root / (client.COPY if arm == "sync" else arm)
    data = target.read_bytes()
    return data if arm == "sync" else gzip.decompress(data)


def visit(service, listener, worker, folder, arm, previous, phase, raw):
    service.arm, service.offline, service.raw = arm, phase == "offline", raw
    target = folder / (client.COPY if arm == "sync" else arm)
    inode = target.stat().st_ino if target.exists() else None
    port = listener.getsockname()[1]
    receipt, row = metrics(
        listener,
        service,
        worker,
        lambda: poll(folder, arm, port, phase == "recover" and folder.name == "A"),
    )
    request = service.request
    if arm == "sync":
        need(request == request_for(previous, json.loads(request)["nonce"]))
    else:
        need(request == b"")
    row.update(
        request_body=len(request),
        response_body=receipt.get("received_bytes", 0),
        status=receipt["status"],
    )
    if phase in ("offline", "unchanged"):
        need(inode == target.stat().st_ino)
    expected = previous if phase == "offline" else raw
    need(loaded(folder, arm) == expected)
    if arm == "sync" and phase != "offline":
        need(receipt["request_bytes"] == len(request))
        for key, value in SELLER.wake.source.metadata(expected, SERIES).items():
            need(receipt[key] == value)
    return row


def total(rows):
    totals = {k: sum(r[k] for r in rows) for k in FIELDS}
    return totals | {
        "attempts": len(rows),
        "confirmed": sum(r["status"] != "hold" for r in rows),
        "bytes": totals["sent"] + totals["received"],
        "bodies": totals["request_body"] + totals["response_body"],
    }


def audit(arm, rows, data, native):
    phases = {phase: [] for phase in PHASES}
    recovered = 0
    for (key, n, previous, phase), row in zip(events(), rows, strict=True):
        exact([row["device"], row["n"], row["phase"]], [key, n, phase])
        need(set(row) == set(FIELDS) | {"device", "n", "phase", "status"})
        need(all(type(row[f]) is int and row[f] >= 0 for f in FIELDS))
        expected = {"offline": "hold", "unchanged": "unchanged"}.get(phase, "synced")
        need(row["status"] == expected and row["us"] > 0)
        index = int(arm != "latest")
        old = data[previous][index] if previous else b""
        raw = data[n][index]
        if phase == "recover" and arm != "latest":
            need(raw.startswith(old))
            observed = [json.loads(line)[3] for line in raw[len(old) :].splitlines()]
            exact(observed, [START + i for i in range(previous + 1, n + 1)])
            recovered += len(observed) - 1
        need(
            row["sent"] > row["request_body"] and row["received"] > row["response_body"]
        )
        if arm == "sync":
            request = request_for(old, "0" * 32)
            need(row["request_body"] == len(request))
            header = json.loads(request) | {
                "end": START + n,
                "size": len(raw),
                "sha256": digest(raw),
            }
            need(raw.startswith(old))
            size = (
                len(SELLER.wake.encode(header)) + 1 + len(compressed(raw[len(old) :]))
            )
            if phase == "offline":
                size = 0
        else:
            need(row["request_body"] == 0)
            size = len(compressed(raw)) if expected == "synced" else 0
        if native or not size:
            need(row["response_body"] == size)
        else:
            need(row["response_body"] > 0)
        phases[phase].append(row)
    return {
        "visits": rows,
        "phases": {k: total(v) for k, v in phases.items()},
        "total": total(rows),
        "after_first": total([r for r in rows if r["phase"] != "first"]),
        "intermediate_at_recovery": recovered,
    }


def sample(root, origin, service, listener, worker, profile):
    data, meta = source.fixtures(profile, root / "posted")
    for arm in ARMS:
        (root / arm).mkdir()
        for key in VISITS:
            provision(origin, root / arm / key, listener.getsockname()[1])
    rows = {arm: [] for arm in ARMS}
    for key, n, previous, phase in events():
        service.public.write_bytes(data[n][1])
        for arm in ARMS:
            index = int(arm != "latest")
            row = visit(
                service,
                listener,
                worker,
                root / arm / key,
                arm,
                data[previous][index] if previous else b"",
                phase,
                data[n][index],
            )
            rows[arm].append(row | {"device": key, "n": n, "phase": phase})
    return meta | {"arms": {arm: audit(arm, rows[arm], data, True) for arm in ARMS}}


def stress_data():
    # The optional stress file is generated directly, avoiding 168 re-publications.
    units = [[f"ITEM{i:046}", 0] for i in range(N)]
    rows = []
    for n in range(1, 169):
        at = START + n
        for i, unit in enumerate(units):
            unit[1] = 100_000_000_000 + i * 168 + n
        page = [SELLER.pages.VERSION, SERIES, at - 1 if n > 1 else 0, at, [[at, units]]]
        rows.append(SELLER.wake.encode(page) + b"\n")
    data = b"".join(rows)
    need(len(data) <= SELLER.MAX_FILE)
    return data


def server_only(folder, port, raw):
    """If the client timed out, separately time the service for a matching cursor."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(folder / "ca.pem"))
    payload = request_for(raw, secrets.token_hex(16))
    with closing(
        http.client.HTTPSConnection(HOST, port, context=ctx, timeout=10)
    ) as conn:
        conn.request(
            "POST",
            "/offerwatch/v1/sync",
            payload,
            {"Content-Type": "application/json", "Cache-Control": "no-store"},
        )
        with conn.getresponse() as response:
            need(response.status == 200)
            header, member = response.read().split(b"\n", 1)
            exact(
                json.loads(header),
                json.loads(payload)
                | {"size": len(raw), "end": START + 168, "sha256": digest(raw)},
            )
            need(gzip.decompress(member) == b"")
    return {"status": "server_only"}


def stress(root, origin, service, listener, worker):
    raw = stress_data()
    port = listener.getsockname()[1]
    provision(origin, root, port)
    service.public.write_bytes(raw)
    service.arm, service.offline = "sync", False
    result = {"bytes": len(raw), "sha256": digest(raw)}
    for phase in ("first", "unchanged"):
        probe = phase == "unchanged" and result["first"]["status"] == "hold"
        run = (
            (lambda: server_only(root, port, raw))
            if probe
            else (lambda: poll(root, "sync", port))
        )
        receipt, row = metrics(listener, service, worker, run)
        status = receipt["status"]
        prior = b"" if phase == "first" else raw
        need(
            service.request == request_for(prior, json.loads(service.request)["nonce"])
        )
        if status not in ("hold", "server_only"):
            need(loaded(root, "sync") == raw and receipt["lines"] == 168)
        installed = (root / client.COPY).exists()
        if installed:
            need(loaded(root, "sync") == raw)
        elif prior:
            need(probe)
        result[phase] = row | {"status": status, "installed": installed}
    return result


def measure():
    result = {
        "sources": sources(),
        "runtime": [
            sys.version.split()[0],
            ssl.OPENSSL_VERSION,
            zlib.ZLIB_RUNTIME_VERSION,
        ],
        "samples": {},
    }
    with (
        tempfile.TemporaryDirectory() as tmp,
        ThreadPoolExecutor(max_workers=1) as worker,
    ):
        root = Path(tmp).resolve()
        public = root / "public.jsonl"
        public.write_bytes(source.fixtures("sparse")[0][1][1])
        service = Service(public)
        with (
            lab.host(SERIES, public, app=service) as origin,
            socket.socket() as listener,
        ):
            service.port = int(origin.origin.rsplit(":", 1)[-1])
            listener.bind((HOST, 0))
            listener.listen(1)
            listener.settimeout(12)
            for profile in source.PROFILES:
                folder = root / profile
                folder.mkdir()
                result["samples"][profile] = sample(
                    folder, origin, service, listener, worker, profile
                )
            result["stress"] = stress(
                root / "stress", origin, service, listener, worker
            )
    return check(result)


def check(doc):
    exact(doc["sources"], sources())
    need(set(doc) == {"sources", "runtime", "samples", "stress"})
    need(len(doc["runtime"]) == 3 and all(type(s) is str and s for s in doc["runtime"]))
    exact(sorted(doc["samples"]), sorted(source.PROFILES))
    for profile, item in doc["samples"].items():
        data, meta = source.fixtures(profile)
        exact(
            item,
            meta
            | {
                "arms": {
                    arm: audit(
                        arm,
                        item["arms"][arm]["visits"],
                        data,
                        doc["runtime"][-1] == zlib.ZLIB_RUNTIME_VERSION,
                    )
                    for arm in ARMS
                }
            },
        )
    raw = stress_data()
    load = doc["stress"]
    exact(
        load,
        {
            "bytes": len(raw),
            "sha256": digest(raw),
            "first": load["first"],
            "unchanged": load["unchanged"],
        },
    )
    for row in (load["first"], load["unchanged"]):
        need(
            set(row)
            == {"sent", "received", "us", "status", "handler_cpu_us", "installed"}
        )
        need(type(row["installed"]) is bool)
        need(
            all(
                type(row[k]) is int and row[k] > 0
                for k in ["sent", "received", "us", "handler_cpu_us"]
            )
        )
    need(load["first"]["status"] in ("synced", "hold"))
    need(load["first"]["installed"] == load["unchanged"]["installed"])
    if load["first"]["status"] == "hold":
        need(load["unchanged"]["status"] == "server_only")
    else:
        need(load["first"]["installed"])
        need(load["unchanged"]["status"] in ("unchanged", "hold"))
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--measure", action="store_true")
    options.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        record = measure()
        with FILE.open("xb") as out:
            out.write(canonical(record))
        print(digest(FILE.read_bytes()))
    else:
        record = read()
        if args.replay:
            record = measure()
    for profile, item in record["samples"].items():
        for arm, run in item["arms"].items():
            print(
                profile,
                arm,
                run["total"]["bytes"],
                run["after_first"]["bytes"],
                run["total"]["bodies"],
                run["total"]["confirmed"],
            )
    print(record["stress"])
