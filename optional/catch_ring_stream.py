"""Measure real EventSource wakeups and timed polling on a synthetic loopback shop."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from select import select
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread
from time import monotonic_ns, sleep

from tools import offerwatch_catch_pages as pages
from tools import offerwatch_catch_ring as ring
from tools.lantern_latch_pulse_gap_window_overlap_run import view

from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-ring-stream-plan.ko.md"
FILE = ROOT / "results/measured/catch-ring-stream.json"
NODE = Path(__file__).with_suffix(".cjs")
PLAN_SHA = "982d9d1d98870e888a5d13176382f01a6a08b0c1032c32ef9c25acefb9612d1c"
PIN = "6cce8bd51f042ce4c9cbe324ae361413e2f4856fc404f94840700bba702cc6ba"
OFFERS = {0: 120000, 1: 98000, 2: 120000, 5: 90000, 7: 120000}
POLL = {
    "four": (4, 8),
    "shift": (1.5, 5.5, 9.5),
    "fast": tuple(i / 4 for i in range(1, 32, 2)),
}
ARMS = ("stream", *POLL)
CAPS = (100000, 95000)
LOOP = "127.0.0.1"


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(code.replace(marker, b"PIN = " + bytes([34, 34]))),
        "worker": digest(NODE.read_bytes()),
        "selector": ring.VERSION,
    }


def clock():
    return monotonic_ns() // 1000


def wire(req=0, head=0, body=0, count=0):
    return [req, head, body, count]


def add(*counts):
    return [sum(col) for col in zip(*counts, strict=True)]


def framing(counts):
    a, b, c, d = counts
    return {
        "requests": d,
        "request_bytes": a,
        "response_headers": b,
        "body_bytes": c,
        "total_bytes": a + b + c,
    }


def seller_rows():
    rows = []
    last = None
    for tick, price in OFFERS.items():
        table = [100 + tick, {"BOOK": price}]
        row = pages.publish("Store", [last, table] if last else [table])
        rows.append(row)
        last = table
    return rows


class Handler(StreamRequestHandler):
    """Close-delimited SSE, one complete request per connection. Count raw bytes."""

    timeout = 3
    disable_nagle_algorithm = True

    def handle(self):
        req = self.rfile.readline(1024)
        verb, path, version = req.strip().split(b" ")
        need(verb == b"GET" and version == b"HTTP/1.1")
        while True:
            line = self.rfile.readline(2048)
            need(line and len(req) < 8192)
            req += line
            if line == b"\r\n":
                break
        need(b"BOOK" not in req and not any(str(v).encode() in req for v in CAPS))
        need(b"cookie:" not in req.lower() and b"authorization:" not in req.lower())
        stream = path.startswith(b"/events/")
        head = b"HTTP/1.1 200 OK\r\nConnection: close\r\n"
        if stream:
            need(b"text/event-stream" in req)
            n = int(path.split(b"/")[-1])
            need(0 <= n < 5)
            head += b"Content-Type: text/event-stream\r\n\r\n"
            self.wfile.write(head)
            counts = wire(len(req), len(head), 0, 1)
            self.server.streams.append(counts)
            while not self.server.stopped:
                if select([self.connection], [], [], 0.003)[0]:
                    return
                while n < len(self.server.live):
                    frame = b"id: %d\ndata: " % (n + 1) + self.server.live[n] + b"\n\n"
                    self.wfile.write(frame)
                    counts[2] += len(frame)
                    n += 1
        else:
            need(path in (b"/latest", b"/journal"))
            live = self.server.live.copy()
            latest = json.loads(live[-1])[3]
            body = (
                str(latest).encode() if path == b"/latest" else b"\n".join(live) + b"\n"
            )
            head += b"Content-Length: %d\r\n\r\n" % len(body)
            self.server.gets.append(wire(len(req), len(head), len(body), 1))
            self.wfile.write(head + body)


@contextmanager
def market(rows):
    with ThreadingTCPServer((LOOP, 0), Handler) as server:
        server.live = rows[:1]
        server.stopped = False
        server.gets, server.streams = [], []
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield server
        finally:
            server.stopped = True
            server.shutdown()
            thread.join()


def wake():
    """Same process-per-wakeup agent path for both controls and native events."""
    os.umask(0o077)
    port, directory = sys.argv[1:]
    folder = Path(directory)
    db = folder / "ring.db"
    arrived, hint = json.load(sys.stdin)
    reads = []

    def get(path):
        request = f"GET /{path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode(
            "ascii"
        )
        with socket.create_connection((LOOP, int(port)), timeout=2) as conn:
            conn.sendall(request)
            with conn.makefile("rb") as src:
                head, body = src.read(65536).split(b"\r\n\r\n", 1)
        need(
            head
            == b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d" % len(body)
        )
        reads.append(wire(len(request), len(head) + 4, len(body), 1))
        return body.decode("ascii")

    if hint is not None:
        latest = int(get("latest"))
        lines = [hint]
    else:
        journal = get("journal")
        lines = journal.splitlines()
        latest = json.loads(lines[-1])[3]
        cursor = folder / "poll-cursor"
        done = int(cursor.read_text()) if cursor.exists() else 0
        cursor.write_text(str(len(lines)))
        lines = lines[done:]
    origin = folder / "origin"

    def act(op, *args):
        now = (
            max(latest, 100 + (clock() - int(origin.read_text())) // 1_000_000)
            if origin.exists()
            else latest
        )
        cfg = (
            json.loads((folder / "config.json").read_text())
            if not db.exists()
            else None
        )
        return ring.handle(db, [op, now, latest, *args], cfg)

    states = []
    for text in lines:
        report = act("hint", text)
        status = report["status"]
        exact(report, view(status))
        states.append([json.loads(text)[3], status])
    claim = act("claim")
    exact(claim, view(claim["status"]))
    ticket = None
    if claim["status"] == "fetch":
        if hint is not None:
            journal = get("journal")
        latest = json.loads(journal.splitlines()[-1])[3]
        ticket = act("check", journal)
        exact(act("claim"), view("spent"))
    record = {
        "arrived": arrived,
        "end": clock(),
        "latest": latest,
        "hints": states,
        "claim": claim["status"],
        "ticket": ticket,
        "wire": add(*reads),
    }
    with (folder / "observed").open("ab") as out:
        out.write(canonical(record))
    print("done" if ticket else "wait")


def log(folder):
    path = folder / "observed"
    return (
        [json.loads(line) for line in path.read_bytes().splitlines()]
        if path.exists()
        else []
    )


def poll(port, folder):
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "from optional.catch_ring_stream import wake; wake()",
            port,
            folder,
        ],
        cwd=ROOT,
        env={},
        input=canonical([clock(), None]),
        stdout=subprocess.PIPE,
        timeout=3,
        check=True,
    )


def trial():
    rows = seller_rows()
    with (
        tempfile.TemporaryDirectory() as tmp,
        market(rows) as server,
        ThreadPoolExecutor(max_workers=8) as pool,
    ):
        port = str(server.server_address[1])
        processes = []
        folders = {}

        def subscribe(path):
            proc = subprocess.Popen(
                [
                    shutil.which("node"),
                    "--no-warnings",
                    "--experimental-eventsource",
                    NODE,
                    port,
                    path,
                    sys.executable,
                ],
                cwd=ROOT,
                env={},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
            processes.append(proc)
            return proc

        try:
            jobs = []
            for arm in ARMS:
                for i, cap in enumerate(CAPS):
                    folder = Path(tmp) / (arm + str(i))
                    folder.mkdir(mode=0o700)
                    folders[arm, i] = folder
                    (folder / "config.json").write_bytes(
                        canonical(
                            {"series": "Store", "sku": "BOOK", "cap": cap, "stop": 200}
                        )
                    )
                    if arm == "stream":
                        subscribe(folder)
                    else:
                        jobs.append(pool.submit(poll, port, folder))
            for job in jobs:
                job.result()
            until = clock() + 5_000_000
            while not all((folders["stream", i] / "cursor").exists() for i in (0, 1)):
                need(clock() < until and all(p.poll() is None for p in processes))
                sleep(0.01)
            start = clock()
            for folder in folders.values():
                (folder / "origin").write_text(str(start))
            changes = {0: 0}
            events = sorted(
                set(OFFERS) | {1.5, 5.4} | {n for slots in POLL.values() for n in slots}
            )
            for t in events[1:]:
                if t > 8 and all(
                    log(folders["shift", i])[-1]["ticket"] for i in (0, 1)
                ):
                    break
                sleep(max(0, (start + t * 1_000_000 - clock()) / 1_000_000))
                if t in OFFERS:
                    changes[t] = clock() - start
                    server.live.append(rows[len(server.live)])
                if t == 1.5:
                    second = processes[1]
                    need(second.poll() is None)
                    second.terminate()
                    need(second.wait(timeout=2) == -15)
                    stopped = clock() - start
                    need((folders["stream", 1] / "cursor").read_text() == "2")
                if t == 5.4:
                    restarted = clock() - start
                    subscribe(folders["stream", 1])
                for arm, slots in POLL.items():
                    if t in slots:
                        for i in (0, 1):
                            folder = folders[arm, i]
                            if not log(folder)[-1]["ticket"]:
                                jobs.append(pool.submit(poll, port, folder))
            for job in jobs:
                job.result()
            for proc in (processes[0], processes[2]):
                need(proc.wait(timeout=3) == 0)
            paths = {a: [log(folders[a, i]) for i in (0, 1)] for a in ARMS}
            for group in paths.values():
                for seq in group:
                    for item in seq:
                        item["arrived"] -= start
                        item["end"] -= start
            streams = add(*server.streams)
            exact(
                add(*server.gets),
                add(
                    *(r["wire"] for pair in paths.values() for seq in pair for r in seq)
                ),
            )
            data = {
                "changes_us": list(changes.values()),
                "stopped_us": stopped,
                "restarted_us": restarted,
                "decisions": paths,
                "sse": streams,
            }
            return data | {"scores": score(data)}
        finally:
            for p in processes:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=3)


def score(data):
    times = dict(zip(OFFERS, data["changes_us"], strict=True))
    need(times[0] == 0 and all(abs(times[k] - k * 1_000_000) < 200_000 for k in OFFERS))
    need(
        times[1] < data["stopped_us"] < times[2]
        and times[5] < data["restarted_us"] < times[7]
    )
    need(data["sse"][3] == 3 and min(data["sse"]) > 0)
    scores = {}
    for arm in ARMS:
        group = data["decisions"][arm]
        need(len(group) == 2)
        decisions = []
        totals = [data["sse"] if arm == "stream" else wire()]
        for i, seq in enumerate(group):
            first = 1 if i == 0 else 5
            need(seq[0]["end"] < 0 and seq[0]["latest"] == 100)
            pending = 0
            prior = None
            for j, item in enumerate(seq):
                need(
                    item["arrived"] <= item["end"]
                    and (prior is None or item["arrived"] >= prior)
                )
                prior = item["end"]
                if arm != "stream" and j:
                    due = POLL[arm][j - 1] * 1_000_000
                    need(abs(item["arrived"] - due) < 200_000)
                actual = item["latest"] - 100
                need(actual in times)
                for stamp, status in item["hints"]:
                    need(stamp == 100 + list(OFFERS)[pending])
                    pending += 1
                    if stamp < item["latest"]:
                        need(status == "gap")
                    else:
                        need(stamp == item["latest"])
                        need(
                            status
                            == ("ready" if OFFERS[actual] <= CAPS[i] else "waiting")
                        )
                ticket = item["ticket"]
                need(len(item["wire"]) == 4 and min(item["wire"]) > 0)
                need(item["wire"][3] == 1 + int(arm == "stream" and ticket is not None))
                totals.append(item["wire"])
                if ticket is not None:
                    need(item["claim"] == "fetch" and j == len(seq) - 1)
                    need(actual in (1, 5) and OFFERS[actual] <= CAPS[i])
                    exact(
                        ticket,
                        view(
                            "review",
                            observed=100 + actual,
                            total=OFFERS[actual],
                            over_at=100 if actual == 1 else 102,
                        ),
                    )
                else:
                    need(
                        item["claim"]
                        == (
                            "gap"
                            if item["hints"] and item["hints"][-1][1] == "gap"
                            else "waiting"
                        )
                    )
            last = seq[-1]
            if arm == "stream":
                exact(
                    [r["latest"] for r in seq],
                    [100, 101] if not i else [100, 101, 105, 105],
                )
                if i:
                    need(
                        seq[1]["end"] < data["stopped_us"]
                        and seq[2]["arrived"] >= data["restarted_us"]
                    )
                    exact(seq[2]["hints"], [[102, "gap"]])
            if last["ticket"]:
                at = last["latest"] - 100
                end = 2 if at == 1 else 7
                delay = last["end"] - times[at]
                slack = times[end] - last["end"]
                need(delay >= 0)
                outcome = "late" if slack <= 0 else "first" if at == first else "later"
                decisions.append(
                    {"result": outcome, "delay_us": delay, "margin_us": slack}
                )
            else:
                need(arm != "stream" and len(seq) == len(POLL[arm]) + 1)
                decisions.append({"result": "miss"})
        scores[arm] = {
            "watches": decisions,
            "first": sum(d["result"] == "first" for d in decisions),
            **framing(add(*totals)),
        }
    return scores


def check(doc):
    exact(doc["sources"], sources())
    need(len(doc["trials"]) == 2)
    for result in doc["trials"]:
        exact(result["scores"], score(result))
    return doc


def measure():
    return check(
        {
            "sources": sources(),
            "node": subprocess.check_output([shutil.which("node"), "--version"], env={})
            .decode()
            .strip(),
            "python": sys.version.split()[0],
            "trials": [trial(), trial()],
        }
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(digest(raw) == PIN and raw == canonical(doc))
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as file:
            file.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            doc = measure()
    for item in doc["trials"]:
        print(json.dumps(item["scores"], sort_keys=True))
