"""Counterbalanced live reservations and returns. Two private no-network namespaces."""

import json
import os
import select
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_unitbell as stream

from . import catch_renew_cartbell_capture as trial
from . import catch_renew_unitbell_store as store
from .catch_renew_cartbell_capture import ROOT, change, launch, need, now, old, wait

FILES = [
    "tools/offerwatch_renew_unitbell.py",
    "tools/offerwatch_renew_unitbell.cjs",
    "optional/catch_renew_unitbell_capture.py",
    "research/catch-renew-unitbell-plan.ko.md",
]
# Four input shapes on identical low prices. Scene, stock held before the
# markdown, stock held after it, minimum time, extra transit.
SCENES = [
    ("last", 2, 1, 820, 0),
    ("enough", 0, 1, 900, 30),
    ("oneLeft", 0, 2, 870, 70),
    ("empty", 0, 3, 910, 10),
    ("lastSlow", 2, 0, 890, 150),
    ("lastAgain", 2, 1, 850, 0),
    ("oneLeftSlow", 0, 2, 1120, 130),
    ("short", 0, 2, 200, 160),
    ("all", 3, 0, 930, 0),
    ("lastWait", 2, 0, 850, 80),
    ("steady", 0, 1, 890, 170),
    ("lastFinal", 2, 1, 1040, 60),
]
# All combinations of two queue delays, three transit delays and four loss patterns.
LOSSES = ("none", "pulse", "witness", "both")
MODES = ("probe", "first", "repeat", "fast", "back")


def rapid(mode):
    return mode in ("probe", "fast", "back")


def reverse(mode):
    return mode in ("back", "repeat")


def plan(mode):
    need(mode in MODES)
    rows = [["base", "idle", 0, 0, 0, "none"]]
    if rapid(mode):
        rows.append(["entry", "queenLow", 0, 0, 0, "none"])
        grid = [
            (queue, lag, lost)
            for lag in (0, 30, 140)
            for queue in (0, 240)
            for lost in LOSSES
        ]
        if mode == "probe":
            grid = [(240, 10, "none"), (0, 0, "pulse"), (0, 20, "both")]
        for j, (queue, lag, lost) in enumerate(grid[::-1] if reverse(mode) else grid):
            rows.append(["stop", "hold3" if j % 2 else "hold2", 1100, lag, queue, lost])
            rows.append(["return", "release", 560, lag, queue, "none"])
        rows.append(["end", "queenHigh", 1250, 0, 0, "none"])
    else:
        for name, prior, qty, delay, lag in SCENES[::-1] if reverse(mode) else SCENES:
            if prior:
                rows.append([name, "hold" + str(prior), 0, lag, 0, "none"])
            rows.append([name, "queenLow", 0, lag, 0, "none"])
            rows.append(
                [name, "hold" + str(qty) if qty else "release", delay, lag, 0, "none"]
            )
            rows.append([name, "queenHigh", 990 if prior else 525, lag, 0, "none"])
            if qty:
                rows.append([name, "release", 0, lag, 0, "none"])
    rows.append(["end", "idle", 0, 0, 0, "none"])
    return rows


def driver():
    code = (
        trial.driver()
        .decode()
        .replace("100000", "196000")
        .replace("queen-one", "queen-flat")
    )
    code = change(
        code,
        'const bell = require("/lab/bell.cjs");',
        """const bell = require("/lab/unit.cjs");
const rapid=["fast","back","probe"].includes(process.argv[2]);""",
    )
    code = change(code, "repeat: true,", "repeat: true, returns:true, qty:2,")
    code = change(
        code,
        "input: fd,",
        'input: fd, format:rapid||i===3?"json":"html",optimistic:!rapid&&i===0,',
    )
    code = change(code, "cap: caps[i],", "cap: caps[i],returns:true,qty:2,")
    return change(
        code,
        "rec.callback = [",
        "assert.equal(offer.qty,2);rec.qty=offer.qty;rec.reason=offer.reason; rec.callback = [",
    ).encode()


def screen():
    code = (ROOT / trial.EXTRA[2]).read_text()
    return (
        code.replace("100000", "196000")
        .replace("100001", "196001")
        .replace("할인   ·   배송비 포함", "2개 · 배송 포함")
        .encode()
    )


def programs():
    gate = (ROOT / FILES[0]).read_text()
    host = (ROOT / FILES[1]).read_text()
    # The permissive comparator exists only in this isolated benchmark.
    return {
        "prior.py": (ROOT / "tools/offerwatch_renew_quietbell_gate.py").read_bytes(),
        "gate.py": change(
            gate, "allow_optimistic = False", "allow_optimistic = True"
        ).encode(),
        "unit.cjs": change(
            host, "const simulate = false;", "const simulate = true;"
        ).encode(),
        "host.cjs": driver(),
        "screen.py": screen(),
    }


def sandbox(folder):
    cmd = trial.sandbox(folder)
    for name, src in programs().items():
        dst = folder / name
        dst.write_bytes(src)
        if name == "screen.py":
            cmd[cmd.index(ROOT / trial.EXTRA[2])] = dst
        if name in ("unit.cjs", "prior.py"):
            i = cmd.index("--remount-ro")
            cmd[i:i] = ["--ro-bind", dst, "/lab/" + name]
    return cmd


def sources():
    return (
        trial.sources()
        | store.sources()
        | {p: old.lab.digest((ROOT / p).read_bytes()) for p in FILES}
        | {"unit-" + k: old.lab.digest(v) for k, v in programs().items()}
    )


class Reader:
    def __init__(self, process):
        self.child = process
        self.part = b""

    def take(self):
        while b"\n" not in self.part:
            need(select.select([self.child.stdout], [], [], 40)[0])
            raw = os.read(self.child.stdout.fileno(), 16384)
            need(raw and len(self.part) < 32768)
            self.part += raw
        line, self.part = self.part.split(b"\n", 1)
        return json.loads(line, object_pairs_hook=old.lab.unique)


def run(agent, shop, receive, m, mode):
    kinds = ["json"] * 4 if rapid(mode) else ["html"] * 3 + ["json"]
    writers = [stream.Publisher(m, fmt) for fmt in kinds]
    rows = []
    with ExitStack() as control:
        pools = [
            control.enter_context(ThreadPoolExecutor(max_workers=1)) for _ in writers
        ]
        order = list(range(4))
        if reverse(mode):
            order.reverse()
        for item in plan(mode):
            _, op, delay, lag, queue, lost = item
            if rows:
                wait(rows[-1]["store"]["after"] + 1000 * delay)
            row = {"step": item, "packets": [], "ask": now()}
            shop.stdin.write((op + "\n").encode())
            shop.stdin.flush()
            signal = row["pulse"] = receive.take()
            row["heard"] = now()
            jobs = []

            def publish(
                i,
                source,
                at,
                kind,
                u,
                fee,
                left,
                lag=lag,
                queue=queue,
                row=row,
                jobs=jobs,
            ):
                w = writers[i]
                seq = w.rev + 1
                packet = w.issue(seq, at, kind, u, fee, left)
                pause = lag + (queue if source == "quote" else 0)
                meta = {
                    "i": i,
                    "seq": seq,
                    "source": source,
                    "body": [kind, u, fee, left],
                    "stamp": at,
                    "ready": now(),
                    "bytes": len(packet),
                    "delay": pause,
                }
                row["packets"].append(meta)
                jobs.append(
                    pools[i].submit(
                        trial.send, agent, i, packet, meta["ready"] + 1000 * pause, meta
                    )
                )

            if (
                rapid(mode)
                and signal["state"] == "held"
                and lost not in ("both", "pulse")
            ):
                at = stream.fg.clock()
                for i in order:
                    if i in (1, 3):
                        publish(
                            i, "pulse", at, "limit", None, None, 3 - signal["units"]
                        )
            proof = row["witness"] = receive.take()
            row["proved"] = now()
            if rapid(mode) and proof["held"] and lost not in ("both", "witness"):
                at = stream.fg.clock()
                for i in order:
                    if i in (2, 3):
                        publish(i, "witness", at, "limit", None, None, proof["free"])
            r = row["store"] = receive.take()
            row["received"] = now()
            need(r["op"] == op and r["free"] == proof["free"])
            at = stream.fg.clock()
            for i in order:
                kind = (
                    "count" if rapid(mode) or i >= 2 else ("flag" if i == 0 else "pair")
                )
                left = min(r["free"], {"flag": 1, "pair": 2, "count": 3}[kind])
                publish(i, "quote", at, kind, r["unit"], r["shipping"], left)
            row["baskets"] = receive.take()
            for task in jobs:
                task.result()
            rows.append(row)
    return rows


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-unitbell-{mode}.json"


def measure(mode):
    before = sources()
    with (
        tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as folder,
        launch(store.command(reverse(mode)), {"PATH": "/usr/bin:/bin"}) as shop,
        launch([*sandbox(Path(folder)), mode], {}) as agent,
    ):
        receive = Reader(shop)
        setup = receive.take()
        market = trial.read(agent)["ready"]
        need(setup["ready"])
        rows = run(agent, shop, receive, market, mode)
        shop.stdin.write(b"close\n")
        shop.stdin.flush()
        close = receive.take()
        time.sleep(0.36)
        agent.stdin.close()
        result = trial.read(agent)
    old.exact(before, sources())
    return {
        "sources": before,
        "mode": mode,
        "market": market,
        "setup": setup,
        "rows": rows,
        "close": close,
        "trial": result,
    }


if __name__ == "__main__":
    for label in sys.argv[1:]:
        target = path(label)
        need(not target.exists())
        data = measure(label)
        results = data["trial"]["stream"]
        print(
            label,
            results["stats"],
            len(results["batches"]),
            len(results["reviews"]),
            flush=True,
        )
        if label != "probe":
            raw = old.lab.canonical(data)
            with target.open("xb") as f:
                f.write(raw)
            print(label, old.lab.digest(raw), flush=True)
