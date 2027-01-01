"""Sensitivity to the interruption phase and to delayed private reads."""

import json
import subprocess
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstrecall_repair_live as prior

live, need, db, ROOT = prior.live, prior.need, prior.db, prior.ROOT
SCRIPT = Path(__file__).with_suffix(".cjs")
PLAN = ROOT / "research/catch-renew-firstrecall-priority-plan.ko.md"
SCHEDULE = [
    (case, t)
    for t in [15, 90, 155]
    for case in (
        ["up", 0, 290, 570, "slow"] if t != 90 else ["slow", 570, 290, 0, "up"]
    )
]


def sources():
    return prior.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in [
            Path(__file__),
            SCRIPT,
            PLAN,
            ROOT / "tools/offerwatch_renew_firstrecall_watch.js",
        ]
    }


class Request(live.Request):
    def do_GET(self):
        if self.path.endswith("/status") and self.server.slow:
            time.sleep(0.145)
        super().do_GET()

    def events(self, k, kind):
        period = {"html": 75, "json": 160}[kind]
        s = self.server
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        last = None
        try:
            with s.cond:
                while not s.shutdown_now:
                    p = s.latest[k]
                    if s.freeze or (
                        last and p[4] == last[4] and p[3] - last[3] < period
                    ):
                        s.cond.wait(0.1)
                        continue
                    last = p
                    self.wfile.write(("data: " + live.host.encode(p) + "\n\n").encode())
                    self.wfile.flush()
                    if p[-1] != "taken":
                        s.cond.wait_for(lambda: s.shutdown_now, timeout=6)
        except (BrokenPipeError, ConnectionResetError):
            pass


def trial(folder, call, case, phase):
    seller = live.Seller(folder / "seller.db")
    seller.RequestHandlerClass = Request
    seller.daemon_threads = (
        False  # Drain outstanding delayed reads before removing the ledger.
    )
    seller.slow = case == "slow"
    try:
        ready = call(seller.open())
        time.sleep(0.5 + phase / 1000)
        frozen = db.now()
        if case != "up":
            seller.set_freeze(True)
        if type(case) is int:
            time.sleep(case / 1000)
        begin = db.now()
        result = db.transact(
            seller.path,
            "revise",
            {"revision": 0, "budget": 5000, "stockA": 1, "stockB": 1},
        )
        committed = db.now()
        time.sleep(0.85)
        resume = db.now()
        seller.set_freeze(False)
        time.sleep(0.42)
        cards = call(None)
    finally:
        seller.finish()
    return {
        "case": case,
        "phase": phase,
        "ready": ready,
        "frozen": frozen,
        "begin": begin,
        "commit": committed,
        "result": result,
        "resume": resume,
        "cards": cards,
    }


def run():
    data = {"sources": sources(), "trials": []}
    with subprocess.Popen(
        ["node", SCRIPT],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as p:

        def call(body):
            p.stdin.write(json.dumps(body) + "\n")
            p.stdin.flush()
            return json.loads(p.stdout.readline())

        try:
            data["browser"] = json.loads(p.stdout.readline())
            for case, phase in SCHEDULE:
                with tempfile.TemporaryDirectory() as d:
                    data["trials"].append(trial(Path(d), call, case, phase))
            p.stdin.close()
            need(p.wait(timeout=15) == 0)
        finally:
            if p.poll() is None:
                p.terminate()
    need(data["sources"] == sources())
    return data


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
