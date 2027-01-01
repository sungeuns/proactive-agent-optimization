"""Run only in catch_renew_broadcast_run.sh's temporary disconnected machine."""

import hashlib
import json
import subprocess
import sys
import threading
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tools import offerwatch_renew_broadcast as p

from . import catch_renew_bell_live as b

need, now = b.need, b.now
cases = (
    ["open"] * 3
    + ["resume"] * 3
    + ["trim"] * 3
    + ["clone"] * 3
    + ["resume", "resume", "revoke", "late", "duplicate", "straggler"]
)


def digest(data):
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def events(policy, k, has_id):
    if policy == "open":
        return [2, 3]
    result = [2, 3] if has_id and k == "journal" and policy != "trim" else [3]
    if policy in ("duplicate", "straggler"):
        result.append(3 if policy == "duplicate" else 2)
    return result


@contextmanager
def origin():
    trials = {}

    class Server(ThreadingHTTPServer):
        request_queue_size = 32

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<!DOCTYPE html><title>Local lab</title>")
                return
            _, key, mode = self.path.split("/")
            policy, docs, trace, middle, finish = trials[key]
            need(
                mode in p.ARMS
                and not self.headers.get("Cookie")
                and not self.headers.get("Authorization")
            )
            prev = self.headers.get("If-None-Match")
            last = self.headers.get("Last-Event-ID")
            seq = 1 + sum(x[0] == mode for x in trace)
            entry = [mode, now(), prev, last, []]
            trace.append(entry)

            def send(body):
                self.wfile.write(body.encode("ascii"))
                self.wfile.flush()
                entry[-1].append([now(), len(body), digest(body)])

            if mode not in p.CHANNELS:
                idx = 2 if mode == "visit" else 1 if prev is None else 3
                body = p.public(idx, docs[idx], mode)
                etag = p.tag(body)
                self.send_response(304 if prev == etag else 200)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-store")
                self.send_header(
                    "Content-Type",
                    "text/html" if mode != "visit" else "application/json",
                )
                self.end_headers()
                send("" if prev == etag else body)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            def msg(phase, ident):
                send(
                    f"retry: 400\nid: {ident}\ndata: "
                    + p.public(phase, docs[phase], mode)
                    + "\n\n"
                )

            if seq == 1:
                msg(1, 1)
                if policy != "open":
                    return
            for i, key in enumerate(events(policy, mode, last == "1")):
                ready = middle if policy == "open" and key == 2 else finish
                if not ready.wait(9):
                    return
                msg(
                    key,
                    4
                    if i
                    and key <= 3
                    and policy in ("duplicate", "straggler")
                    and i == len(events(policy, mode, last == "1")) - 1
                    else key,
                )

    with Server(("127.0.0.1", 0), Handler) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            yield trials, server.server_port
        finally:
            server.shutdown()
            t.join(2)


@contextmanager
def browser():
    with subprocess.Popen(
        ["node", "optional/catch_renew_broadcast_browser.cjs"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as pro:

        def step(*cmd):
            print(json.dumps(cmd), flush=True, file=pro.stdin)
            return json.loads(pro.stdout.readline())

        try:
            yield json.loads(pro.stdout.readline()), step
        finally:
            if pro.poll() is None:
                print('["stop"]', file=pro.stdin, flush=True)
                pro.stdin.close()
                pro.wait(10)


def run(probe):
    b.bootstrap()
    with ExitStack() as stack:
        ask, phase, v, log = b.fixture(stack)
        trials, port = stack.enter_context(origin())
        chrome, step = stack.enter_context(browser())
        screens = {m: stack.enter_context(b.lab.nd.desktop()) for m in p.ARMS}
        blank = {m: s.snapshot() for m, s in screens.items()}
        need(len(set(blank.values())) == 1)
        out = {
            "browser": chrome,
            "versions": ask("versions"),
            "before": ask("orders")["count"],
            "cases": [],
            "blank": blank["plain"],
        }
        for j in [0, 3, 9, 15, 17] if probe else range(18):
            policy = cases[j]
            watch = 0x5555 if j == 13 else 65535 ^ (1 << ((5 * j + 4) % 16))
            mask = (
                0
                if j == 12
                else 0xAAAA
                if j == 13
                else 0x9365
                if j % 3 == 1
                else 1 << ((5 * j + 3) % 16)
            )
            print("start", j, policy, flush=True)
            since = now()
            end = ((since + 7500) // 1000) * 1000
            docs = {1: phase("reset", end)}
            trace = []
            middle, finish = threading.Event(), threading.Event()
            trials[str(j)] = (policy, docs, trace, middle, finish)
            need(step("begin", port, j, policy))
            revoked = now() if j == 14 else None
            if revoked:
                need(step("revoke"))
            b.wait(since + 850)
            docs[2] = phase("regular", end, mask)
            middle.set()
            need(step("middle"))
            b.wait(since + 1750)
            docs[3] = phase("deal", end)
            if policy == "late":
                b.wait(end - 850)
            release = now()
            finish.set()
            logs = step("end")
            at = now()
            picks = p.decide(logs, since, at, watch, revoked is None)
            quotes = {}
            for i in range(len(p.ARMS)):
                k = p.ARMS[(j + i) % len(p.ARMS)]
                if picks[k] and now() < end - 1600:
                    q = b.quote(v, picks[k], end)
                    need(q[-1] <= 100000)
                    quotes[k] = q
            frames = b.display(screens, blank, quotes, end, j) if quotes else {}
            b.wait(end + 1040)
            post = phase("read", end)
            late = b.quote(v, p.html.NAMES[(5 * j + 3) % 16], now() + 7000)
            compact = {}
            for k, obs in logs.items():
                compact[k] = [[*r[:-1], len(r[-1]), digest(r[-1])] for r in obs]
            case = {
                "j": j,
                "policy": policy,
                "since": since,
                "end": end,
                "watch": watch,
                "mask": mask,
                "docs": docs,
                "trace": trace,
                "release": release,
                "revoked": revoked,
                "logs": compact,
                "at": at,
                "picks": picks,
                "quotes": quotes,
                "frames": frames,
                "post": post,
                "late": late,
            }
            out["cases"].append(case)
            (b.OUT / f"{j}.json").write_bytes(b.wire.encode(case))
            print("done", j, end - at, picks, flush=True)
        out["after"] = ask("orders")["count"]
        out["requests"] = len(log.read_text().splitlines())
        out["references"] = b.refs(screens["plain"], out["blank"])
        (b.OUT / "trial.json").write_bytes(b.wire.encode(out))
        print("OK", out["browser"], len(out["cases"]), out["requests"], flush=True)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    run(bool(sys.argv[1:]))
