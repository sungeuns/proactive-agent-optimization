"""Restart an opted-in lab agent for each of four matched store representations."""

import hashlib
import os
import platform
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

if __package__:
    from tools import lantern_latch as inbox
    from tools import lantern_latch_continue as follow

    from . import lantern_latch_gap as gap
    from .lantern_latch_gap import (
        CAP,
        COUNT,
        FOCUS,
        PANELS,
        ROOT,
        SLOT,
        base,
        command,
        lab,
        merchant,
        need,
        now,
        prev,
        recorded,
        route,
        run,
        seller,
        sprint,
        wire,
        worker,
        wp,
    )

    ARMS = ("html_now", "json_now", "html_history", "json_history")
    CASES = gap.CASES + (
        ("expired", (7000, 4000)),
        ("second", (7000, 4000, 5001, 3000)),
    )
    f = wire.f


def schedule(i):
    if i < len(gap.CASES):
        return gap.schedule(i)
    return [
        lab.frame(single=fee, prefix=9100 + 10 * i + j)
        for j, fee in enumerate(CASES[i][1])
    ]


def sources():
    return gap.sources() | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "research/lantern-latch-return-plan.ko.md",
            "optional/lantern_latch_return.py",
            "tools/lantern_latch_continue.py",
        )
    }


def settings(arm, seq):
    need(arm in ARMS)
    return {
        "mode": "current" if arm.endswith("_now") else "history",
        "expected": seq,
        "code": FOCUS,
        "cap": CAP,
    }


def ordinary(board):
    """Visible regional price list. No revision history or hidden machine fields."""
    wire.resume.validate(board, raw=True)
    lines = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>배송 포함 가격</title>',
        f"<h1>{board['sku']}</h1>",
        f"<p>매장 {board['series']} · 상품 {board['item']} · 게시 {board['seq']}</p>",
        "<table><tr><th>우편번호 시작</th><th>끝</th><th>배송 포함 가격</th></tr>",
    ]
    for lo, hi, amount in board["totals"]:
        lines.append(f"<tr><td>{lo}</td><td>{hi}</td><td>{amount:,}원</td></tr>")
    return "\n".join([*lines, "</table></html>"]).encode()


def parse_price(raw):
    """A reader tied to exactly this store's Korean HTML template."""
    need(type(raw) is bytes and 0 < len(raw) <= f.MAX)
    text = raw.decode()
    sku, series, item, seq = re.search(
        r"<h1>([^<]+)</h1>\n<p>매장 (\S+) · 상품 (\d+) · 게시 (\d+)</p>", text
    ).groups()
    rows = re.findall(
        r"<tr><td>(\d{5})</td><td>(\d{5})</td><td>([0-9,]+)원</td></tr>", text
    )
    board = {
        "sku": sku,
        "series": series,
        "item": int(item),
        "seq": int(seq),
        "totals": [[lo, hi, int(value.replace(",", ""))] for lo, hi, value in rows],
    }
    need(ordinary(board) == raw)
    return board


def payload(steps):
    result = None
    for step in steps:
        packet = step["full"][1][0]
        board = wire.seller.advisory(packet["state"], packet["seq"])
        result = wire.resume.advance(result, board)
    return {
        "html_now": ordinary(board),
        "json_now": f.encode(wire.resume.advance(None, board)),
        "html_history": wire.resume.page(result),
        "json_history": f.encode(result),
    }


def normalize(arm, raw):
    need(arm in ARMS)
    if arm == "html_now":
        return f.encode(wire.resume.advance(None, parse_price(raw)))
    need(raw.startswith(b"<table>" if arm == "html_history" else b"{"))
    return raw


@contextmanager
def relay():
    """Match delay and content-type across representations on loopback only."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            arm = self.path[1:]
            if arm not in self.server.jobs:
                self.send_error(404)
                return
            arrival = now()
            raw = self.server.jobs[arm]
            time.sleep(0.025)
            self.server.log[arm] = [arrival, now()]
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/html; charset=utf-8"
                if arm.startswith("html")
                else "application/json",
            )
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.jobs, server.log = {}, {}
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def fetch(server, arm):
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
    start = now()
    try:
        conn.request("GET", "/" + arm)
        response = conn.getresponse()
        body = response.read(f.MAX + 1)
        stop = now()
        mime = response.headers.get_content_type()
        need(response.status == 200 and body == server.jobs[arm])
        need(mime == ("text/html" if arm.startswith("html") else "application/json"))
        trace = [start, *server.log[arm], stop, len(body), base.digest(body), mime]
        return trace, body
    finally:
        conn.close()


def device():
    """An isolated Python process receives one command and exits after commit."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tools import lantern_latch as latch
    from tools import lantern_latch_continue as agent

    op, db, queue = sys.argv[1:]
    data, registration = agent.f.parse(sys.stdin.buffer.readline())
    body = sys.stdin.buffer.read(agent.f.MAX + 1) or None
    reply = {
        "pid": os.getpid(),
        "isolated": bool(sys.flags.isolated),
        "input": data,
        "body_sha256": hashlib.sha256(body).hexdigest() if body else None,
        "result": agent.handle(Path(db), op, data, body),
    }
    if registration is not None:
        reply["inbox_input"] = registration
        reply["inbox"] = latch.handle(Path(queue), "Lab", op, registration)
    sys.stdout.buffer.write(agent.f.encode(reply))


def launch(path, queue, op, data, raw, registration):
    cmd = [sys.executable, "-I", "-B", __file__, op, str(path), str(queue)]
    answer = subprocess.check_output(
        cmd,
        input=f.encode([data, registration]) + b"\n" + (raw or b""),
        timeout=5,
    )
    reply = f.parse(answer)
    need(reply["isolated"] and reply["result"]["may_display"] is False)
    return reply


def parallel(pool, fn):
    tasks = {arm: pool.submit(fn, arm) for arm in ARMS}
    return {arm: task.result() for arm, task in tasks.items()}


def restore(pool, paths, queues, op, head, bodies=None):
    def one(arm):
        private = None
        if op == "init":
            data = settings(arm, head["seq"])
            private = head | {"watches": [{"slot": SLOT, "code": FOCUS, "cap": CAP}]}
        elif op == "sync":
            data = {"expected": head["seq"]}
        else:
            need(op == "withdraw")
            data, private = {}, {"slot": SLOT}
        raw = normalize(arm, bodies[arm]) if bodies else None
        return recorded(launch, paths[arm], queues[arm], op, data, raw, private)

    return parallel(pool, one)


def lookup(packets, pending):
    """Only after a positive trigger, identify the live episode in the lab journal."""
    need(
        (pending["since"], pending["through"])
        == (packets[0]["seq"], packets[-1]["seq"])
    )
    previous = None
    origin = None
    for packet in packets:
        state = packet["state"]
        total = route.prices(state)[route.locate(route.partition(state), FOCUS)]
        if total > CAP:
            origin = None
        elif previous is not None and previous > CAP:
            origin = packet["seq"]
        previous = total
    need(
        origin and pending["total"] == previous and pending["origin"] in (None, origin)
    )
    return origin


def display(row, screens, i, queues, site, proc, path, packets, meta):
    """One seller proof per recovered original, independent one-time handoffs."""
    candidates = {}
    for arm, (_, receipt, _) in row["sync"].items():
        pending = receipt["result"]["pending"]
        if pending is not None:
            candidates[arm] = lookup(packets, pending)
    if candidates:
        row["lookup"] = candidates
        need(len(set(candidates.values())) == 1)
    values = dict.fromkeys(ARMS)
    current = (site, proc, path, packets[-1], meta["until"])
    if candidates:
        origin = next(iter(candidates.values()))
        j = origin - packets[0]["seq"]
        event = row["steps"][j]["notice"][1]
        need(0 < j < len(packets) and event["seq"] == origin)
    if candidates and now() < event["expires"]:
        row["accept"] = {
            k: recorded(inbox.handle, queues[k], "Lab", "accept", event)
            for k in candidates
        }
        suffix = packets[j - 1 :]
        msg, _, zones = merchant.prepare(suffix, now())
        need(msg == event)
        carts = row["checks"] = recorded(
            proc.carts, list(zones.values()), standalone=True
        )
        row["before"] = recorded(run.current, *current)
        need(row["before"][1]["agrees"])
        row["issued"] = recorded(merchant.authorize, suffix, carts[1], now())
        proof = row["issued"][1]
        req = {"take_once": True, "head": seller.latest(site.dir), "proof": proof}
        for key in ("host", "again"):
            row[key] = {
                k: recorded(inbox.handle, queues[k], "Lab", "pending", req)
                for k in candidates
            }
        for k in candidates:
            ready = row["host"][k][1]["ready"]
            need(len(ready) <= 1 and not row["again"][k][1]["ready"])
            if ready:
                values[k] = ready[0]["sample_krw"]
        checked, deadline = proof["checked"], proof["expires"]
    row["final"] = recorded(run.current, *current)
    need(row["final"][1]["agrees"])
    if "issued" not in row:
        checked = now()
        deadline = checked + 910
    with patch.object(gap, "ARMS", ARMS):
        row["display"] = gap.display(screens, i, values, deadline, checked)
    print(row["case"], values, deadline - row["display"]["start"], flush=True)


def exercise(site, proc, screens, server):
    reader = route.Reader([*site.php, wp.PHAR], site.site, site.env, 10, "LOC01")
    path = site.dir / "return.sqlite"
    rows = []
    with route.tap.listen(site.dir) as sock, ThreadPoolExecutor(5) as pool:
        sock.settimeout(2)
        for i, (name, _) in enumerate(CASES):
            paths = {k: site.dir / f"device-{i}-{k}.sqlite" for k in ARMS}
            queues = {k: site.dir / f"inbox-{i}-{k}.sqlite" for k in ARMS}
            row = {"case": name, "steps": []}
            packets = []
            configs = schedule(i)
            for j, config in enumerate(configs):
                edit = recorded(lab.edit, site, config)
                need(sock.recv(16) == b"tap")
                if j == len(configs) - 1:
                    oracle = pool.submit(recorded, reader.call, FOCUS)
                full = recorded(sprint.publish, proc, path, reader)
                packet, meta = full[1]
                packets.append(packet)
                notice = recorded(seller.ingest, site.dir, packet)
                row["steps"].append({"edit": edit, "full": full, "notice": notice})
                head = seller.head(packet)
                if j == 0:
                    row["init"] = restore(
                        pool, paths, queues, "init", head, payload(row["steps"])
                    )
                if name == "withdraw" and j == 1:
                    row["withdraw"] = restore(pool, paths, queues, "withdraw", head)
            if name == "expired":
                time.sleep(max(0, packet["expires"] + 10 - now()) / 1000)
            server.log = {}
            server.jobs = payload(row["steps"])
            received = parallel(pool, lambda arm: fetch(server, arm))
            row["requests"] = {k: v[0] for k, v in received.items()}
            bodies = {k: v[1] for k, v in received.items()}
            head = seller.latest(site.dir)
            need(head == seller.head(packet))
            row["sync"] = restore(pool, paths, queues, "sync", head, bodies)
            if name in ("first", "expired"):
                row["retry"] = restore(pool, paths, queues, "sync", head, bodies)
                for k in ARMS:
                    need(
                        row["retry"][k][1]["result"]["pending"]
                        == row["sync"][k][1]["result"]["pending"]
                    )
            row["cart"] = oracle.result(timeout=4)
            display(row, screens, i, queues, site, proc, path, packets, meta)
            if row.get("lookup"):
                row["ack"] = {
                    k: recorded(
                        follow.handle, paths[k], "ack", {"through": head["seq"]}
                    )
                    for k in row["lookup"]
                }
            row["replay"] = restore(pool, paths, queues, "sync", head, bodies)
            need(all(p[1]["result"]["pending"] is None for p in row["replay"].values()))
            rows.append(row)
    return rows


def measure():
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
        relay() as server,
    ):
        screens = [stack.enter_context(base.display.desktop()) for _ in ARMS]
        for screen in screens:
            prev.calibrate(screen)
        with lab.isolated() as site, worker(site) as proc:
            data = {
                "sources": sig,
                "store": site.initial,
                "activation": site.activation,
                "templates": [s.templates for s in screens],
                "runtime": {
                    "python": platform.python_version(),
                    "sqlite": sqlite3.sqlite_version,
                    "device": "python -I -B",
                },
                "before": command(site, COUNT),
            }
            data["rows"] = exercise(site, proc, screens, server)
            data["after"] = command(site, COUNT)
            need(data["before"] == data["after"] and sig == sources())
    with (
        lab.isolated() as ref,
        patch.object(run, "CASES", CASES),
        patch.object(run, "schedule", schedule),
    ):
        data["reference_before"] = command(ref, COUNT)
        need(
            ref.initial == data["store"] and data["before"] == data["reference_before"]
        )
        data["reference"] = run.reference_pass(ref)
        data["reference_after"] = command(ref, COUNT)
        need(data["reference_before"] == data["reference_after"] and sig == sources())
    return data


if __name__ == "__main__":
    if __package__:
        need(sys.argv[1:] == ["--measure"])
        sprint.save(measure())
    else:
        device()
