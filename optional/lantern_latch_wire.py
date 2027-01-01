"""Replay timed WooCommerce updates via loopback HTTP to four isolated desktops."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

from tools import lantern_latch_board as seller
from tools import lantern_latch_cancel as alert
from tools import lantern_latch_resume as resume

from . import lantern_latch_trial as prior
from .lantern_latch_run import (
    FOCUS,
    PANELS,
    ROOT,
    base,
    need,
    now,
    prev,
    recorded,
    sprint,
)

f = resume.f
ARMS = ("none", "current", "peaks", "html")
CONDITIONS = ("online", "short", "long", "offline")
CASES = (
    ("other", 100000),
    ("lower", 100000),
    ("over", 100000),
    ("return", 100000),
    ("new_sale", 100000),
    ("inside", 100000),
    ("inside", 99000),
)
SLEEP = {"online": 0, "short": 15, "long": 180, "offline": 0}


def sources():
    return {"store": prior.PIN} | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "research/lantern-latch-resume-plan.ko.md",
            "optional/lantern_latch_wire.py",
            "tools/lantern_latch_board.py",
            "tools/lantern_latch_cancel.py",
            "tools/lantern_latch_resume.py",
            "optional/native_display.py",
        )
    }


def cases(doc):
    index = {r["case"]: r for r in doc["rows"]}
    return [(index[name], cap, mode) for mode in CONDITIONS for name, cap in CASES]


def program(row, mode):
    edits = row["edits"]
    origin = edits[1]["full"][2]
    events = {}
    snapshot = None
    for i, step in enumerate(edits):
        packet = step["full"][1][0]
        board = seller.advisory(packet["state"], packet["seq"])
        snapshot = resume.advance(snapshot, board)
        if i == 1:
            active = {k: board[k] for k in f.HEAD.split()}
            need(origin + 1300 < packet["expires"])
        if i < 2:
            continue
        ready = step["full"][2] - origin
        for offset in (0, 40):
            path = f"/live/{packet['seq']}/{offset}"
            events[path] = (ready + offset, mode == "online", 0, f.encode(board))
    if mode != "online":
        for arm, raw in zip(
            ARMS[1:],
            (f.encode(board), f.encode(snapshot), resume.page(snapshot)),
            strict=True,
        ):
            events["/" + arm] = (ready + 80, mode != "offline", SLEEP[mode], raw)
    return active, events


@contextmanager
def relay():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path
            if path not in self.server.jobs:
                self.send_error(404)
                return
            at = now()
            due, deliver, delay, raw = self.server.jobs[path]
            if at < self.server.started + due:
                self.send_error(409)
                return
            if delay:
                time.sleep(delay / 1000)
            self.server.log[path] = [at, now()]
            if not deliver:
                self.close_connection = True
                return
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/html; charset=utf-8" if path == "/html" else "application/json",
            )
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.jobs = {}
        runner = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        runner.start()
        try:
            yield server
        finally:
            server.shutdown()
            runner.join()


def fetch(port, path):
    conn = HTTPConnection("127.0.0.1", port, timeout=1)
    start = now()
    try:
        conn.request("GET", path)
        reply = conn.getresponse()
        need(reply.status == 200)
        result = reply.read(f.MAX + 1)
        need(0 < len(result) <= f.MAX)
    except RemoteDisconnected:
        result = None
    finally:
        conn.close()
    return start, result, now()


def close_if_needed(raw, path, active, cap, latest):
    if path in ("/peaks", "/html"):
        return (
            resume.decide(resume.read(raw), active, FOCUS, 99000, cap, latest)
            == "close"
        )
    board = f.parse(raw)
    # Current-only comparison is allowed to skip revisions; it cannot see a rebound.
    if path == "/current":
        need(board["seq"] == latest)
        active = active | {"seq": latest - 1}
    return alert.should_close(board, active, FOCUS, 99000)


def play(screens, pool, server, i, row, cap, mode):
    active, events = program(row, mode)
    latest = row["edits"][-1]["full"][1][0]["seq"]
    server.jobs = events
    server.log = {}
    need(all(s.state() == "blank" for s in screens))
    arms = {}
    handles = {}
    futures = {}
    requests = {}
    start = server.started = now()
    for j, screen in enumerate(screens):
        k = ARMS[(j + i) % 4]
        arms[k] = {"screen": j, "sent": now(), "samples": []}
        handles[k] = screen.send("99000", timeout=1100)
    while now() < start + 1260:
        for arm in arms.values():
            arm["samples"].append([now(), screens[arm["screen"]].state(), now()])
        for path, (offset, _, _, _) in events.items():
            if path not in futures and now() >= start + offset:
                futures[path] = pool.submit(fetch, server.server_port, path)
        for path, job in futures.items():
            if path in requests or not job.done():
                continue
            begin, raw, end = job.result()
            requests[path] = [
                begin,
                *server.log[path],
                end,
                now(),
                len(raw) if raw else 0,
                base.digest(raw) if raw else None,
            ]
            if raw is None:
                continue
            if path.startswith("/live/"):
                if path.endswith("/40"):
                    # Identical backup. Never repeat the first decision.
                    need(requests[path[:-2] + "0"][-1] == base.digest(raw))
                    continue
                targets = ARMS
            else:
                targets = (path[1:],)
            close = close_if_needed(raw, path, active, cap, latest)
            if path.startswith("/live/"):
                active = active | {"seq": f.parse(raw)["seq"]}
            for target in targets:
                arm = arms[target]
                if close and "close" not in arm:
                    arm["trigger"] = path
                    arm["close"] = recorded(
                        screens[arm["screen"]].close, handles[target]
                    )
        time.sleep(0.003)
    need(all(s.state() == "blank" for s in screens) and set(requests) == set(events))
    return {
        "start": start,
        "case": row["case"],
        "cap": cap,
        "mode": mode,
        "arms": arms,
        "requests": requests,
    }


def measure():
    doc = prior.load()
    prior.verify(doc)
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        ExitStack() as stack,
        ThreadPoolExecutor(6) as pool,
        relay() as server,
    ):
        screens = [stack.enter_context(base.display.desktop()) for _ in ARMS]
        for screen in screens:
            prev.calibrate(screen)
        rows = []
        for i, (trial, cap, mode) in enumerate(cases(doc)):
            rows.append(play(screens, pool, server, i, trial, cap, mode))
            if len(rows) % len(CASES) == 0:
                print(len(rows), mode, flush=True)
        need(sig == sources())
        return {
            "sources": sig,
            "templates": [s.templates for s in screens],
            "rows": rows,
        }


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())
