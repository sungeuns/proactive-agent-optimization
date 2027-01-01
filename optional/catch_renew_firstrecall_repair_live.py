"""Paired silent network failures and real database read comparisons."""

import json
import subprocess
import tempfile
import time
from contextlib import ExitStack, closing
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstrecall_live as live

ROOT, need, db, host = live.ROOT, live.need, live.db, live.host
SCRIPT = ROOT / "optional/catch_renew_firstrecall_repair_live.cjs"
SCHEDULE = [
    (kind, phase)
    for phase, names in [
        (10, ["up", "silent", "both"]),
        (95, ["silent", "both", "up"]),
        (150, ["both", "up", "silent"]),
    ]
    for kind in names
]


def sources():
    return live.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in [
            SCRIPT,
            Path(__file__),
            ROOT / "research/catch-renew-firstrecall-repair-plan.ko.md",
            ROOT / "tools/offerwatch_renew_firstrecall_repair.js",
        ]
    }


class Request(live.Request):
    def do_GET(self):
        if self.server.freeze and self.server.deny and self.path.endswith("/status"):
            self.send_error(503)
        else:
            super().do_GET()


def trial(folder, call, case, phase):
    seller = live.Seller(folder / "db")
    seller.RequestHandlerClass = Request
    seller.deny = case == "both"
    try:
        sessions = seller.open()
        ready = call(sessions)
        time.sleep(0.5 + phase / 1000)
        if case != "up":
            seller.set_freeze(True)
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
        time.sleep(0.5)
        cards = call(None)
    finally:
        seller.finish()
    return {
        "case": case,
        "phase": phase,
        "ready": ready,
        "tickets": [x["info"] for x in sessions],
        "begin": begin,
        "commit": committed,
        "result": result,
        "resume": resume,
        "cards": cards,
        "sourceReads": seller.stats,
    }


def order():
    for j in range(3):
        modes = ["single", "batch", "changes"]
        for busy in (bool(j % 2), not bool(j % 2)):
            for mode in modes[j:] + modes[:j]:
                yield busy, mode


def measure(path, busy, mode):
    now = 1000

    def clock():
        return now

    db.create(path, 256, 256, 0, 100000, ttl=90000, clock=clock)
    db.transact(
        path,
        "batch",
        {
            "entries": [[f"C{i}", 1, 0, 1, 100000] for i in range(256)],
            "policy": "maximum",
        },
        clock,
    )
    receipts = {
        f"s{i}": db.transact(path, "take", {"cart": f"C{i}"}, clock) for i in range(256)
    }
    with ExitStack() as stack:
        groups = (
            [{k: r} for k, r in receipts.items()] if mode == "single" else [receipts]
        )
        readers = [
            stack.enter_context(closing(host.Reader(path, r, clock))) for r in groups
        ]
        rows = []
        for i in range(60):
            now += 100
            if i == 30:
                db.transact(
                    path,
                    "revise",
                    {"revision": 0, "budget": 256, "stockA": 128, "stockB": 0},
                    clock,
                )
            elif busy:
                db.transact(path, "report", {}, clock)
            t = time.perf_counter_ns()
            answers = {}
            for reader in readers:
                answers.update(reader.read(force=mode != "changes"))
            elapsed = time.perf_counter_ns() - t
            need(len(answers) == 256)
            for n in range(256):
                k = f"s{n}"
                need(
                    answers[k]
                    == [
                        k,
                        1000,
                        91000,
                        now,
                        "revoked" if i >= 30 and n >= 128 else "taken",
                    ]
                )
            rows.append(
                [
                    elapsed,
                    sum(r.queries for r in readers),
                    sum(r.probes for r in readers),
                    sum(p[-1] == "revoked" for p in answers.values()),
                ]
            )
    return [busy, mode, rows]


def run():
    data = {"sources": sources(), "trials": [], "reads": []}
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
    for busy, mode in order():
        with tempfile.TemporaryDirectory() as d:
            data["reads"].append(measure(Path(d) / "merchant", busy, mode))
    need(data["sources"] == sources())
    return data


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
