"""Counterbalanced live reservations and returns. Two private no-network namespaces."""

import json
import os
import select
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools import offerwatch_renew_stockbell as stream

from . import catch_renew_cartbell_capture as trial
from . import catch_renew_stockbell_store as store
from .catch_renew_cartbell_capture import ROOT, change, launch, need, now, old, wait

FILES = [
    "tools/offerwatch_renew_stockbell.py",
    "tools/offerwatch_renew_stockbell.cjs",
    "optional/catch_renew_stockbell_capture.py",
    "research/catch-renew-stockbell-plan.ko.md",
]
# Each scene begins with a verified eligible price. The next interruption can be
# a genuine reservation, a deliberately withheld observation or a price increase.
# Kind of interruption, minimum time before requesting it, additional transit ms.
GAPS = [
    ("held", 850, 0),
    ("unknown", 930, 40),
    ("held", 810, 160),
    ("held", 860, 0),
    ("price", 780, 30),
    ("unknown", 1050, 120),
    ("held", 880, 10),
    ("held", 940, 180),
    ("unknown", 910, 0),
    ("held", 270, 90),
    ("price", 830, 80),
    ("held", 910, 0),
]
# An added queue on lanes 2 and 3 is independent of the shared transit.
# The last field indicates a lost fast notice.
HOLDS = [
    (1020, 0, False),
    (980, 30, False),
    (1150, 150, False),
    (940, 0, False),
    (1150, 0, True),
    (1170, 40, False),
    (1060, 0, False),
    (1080, 210, False),
    (1000, 0, False),
    (990, 10, False),
    (1140, 120, True),
    (1100, 0, False),
]
MODES = ("probe", "first", "repeat", "fast", "back")


def rapid(mode):
    return mode in ("fast", "back", "probe")


def reverse(mode):
    return mode in ("back", "repeat")


def plan(mode):
    need(mode in MODES)
    choices = (
        [("held", *item) for item in HOLDS]
        if rapid(mode)
        else [(*item, False) for item in GAPS]
    )
    if reverse(mode):
        choices.reverse()
    if mode == "probe":
        choices = choices[:2]
    out = [["idle", 0, 0, False, False], ["queenLow", 0, 0, False, False]]
    for kind, delay, lag, lost in choices:
        op, back = {
            "held": ("silentHold", "silentRelease"),
            "unknown": ("idle", "idle"),
            "price": ("queenHigh", "queenLow"),
        }[kind]
        out.append([op, delay, lag, kind == "unknown", lost])
        out.append([back, 450, lag, False, False])
    out.extend([["queenHigh", 1160, 0, False, False], ["idle", 0, 0, False, False]])
    return out


def driver():
    code = trial.driver().decode()
    code = change(
        code,
        'const bell = require("/lab/bell.cjs");',
        """const bell = require("/lab/stock.cjs");
const rapid=["fast","back","probe"].includes(process.argv[2]);""",
    )
    code = change(code, "repeat: true,", "repeat: true, returns:true,")
    code = change(
        code,
        "input: fd,",
        'input: fd, format:rapid||i===3?"json":"html",guess:!rapid&&i===1,',
    )
    code = change(code, "cap: caps[i],", "cap: caps[i],returns:rapid||i!==0,")
    return change(
        code, "rec.callback = [", "rec.reason=offer.reason; rec.callback = ["
    ).encode()


def programs():
    gate = (ROOT / FILES[0]).read_text()
    host = (ROOT / FILES[1]).read_text()
    # The permissive comparator exists only in this isolated benchmark.
    return {
        "prior.py": (ROOT / "tools/offerwatch_renew_quietbell_gate.py").read_bytes(),
        "gate.py": change(gate, "allow_guess = False", "allow_guess = True").encode(),
        "stock.cjs": change(
            host, "const simulate = false;", "const simulate = true;"
        ).encode(),
        "host.cjs": driver(),
    }


def sandbox(folder):
    cmd = trial.sandbox(folder)
    for name, src in programs().items():
        dst = folder / name
        dst.write_bytes(src)
        if name in ("stock.cjs", "prior.py"):
            i = cmd.index("--remount-ro")
            cmd[i:i] = ["--ro-bind", dst, "/lab/" + name]
    return cmd


def sources():
    return (
        trial.sources()
        | store.sources()
        | {p: old.lab.digest((ROOT / p).read_bytes()) for p in FILES}
        | {"stock-" + k: old.lab.digest(v) for k, v in programs().items()}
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
    with ThreadPoolExecutor(max_workers=4) as tx:
        for item in plan(mode):
            op, delay, lag, missing, lost = item
            if rows:
                wait(rows[-1]["store"]["after"] + 1000 * delay)
            row = {"step": item, "packets": [], "ask": now()}
            shop.stdin.write((op + "\n").encode())
            shop.stdin.flush()
            signal = row["pulse"] = receive.take()
            row["heard"] = now()
            jobs = []

            def publish(i, at, total, state, urgent, lag=lag, row=row, jobs=jobs):
                w = writers[i]
                seq = w.rev + 1
                packet = w.issue(seq, at, total, state)
                pause = lag + (240 if rapid(mode) and i >= 2 and not urgent else 0)
                meta = {
                    "i": i,
                    "seq": seq,
                    "action": state,
                    "total": total,
                    "stamp": at,
                    "ready": now(),
                    "urgent": urgent,
                    "bytes": len(packet),
                    "delay": pause,
                }
                row["packets"].append(meta)
                jobs.append(
                    tx.submit(
                        trial.send, agent, i, packet, meta["ready"] + 1000 * pause, meta
                    )
                )

            order = range(3, -1, -1) if reverse(mode) else range(4)
            if rapid(mode) and signal["state"] == "held" and not lost:
                at = stream.fg.clock()
                for i in order:
                    if i % 2 == 1:
                        publish(i, at, None, "held", True)
            r = row["store"] = receive.take()
            row["received"] = now()
            need(r["op"] == op and r["select"] == r["full"])
            at = stream.fg.clock()
            for i in order:
                state = "unknown" if missing else "held" if r["held"] else "ready"
                if i < 2 and not rapid(mode) and state == "held":
                    state = "unknown"
                publish(i, at, r["select"] if state == "ready" else None, state, False)
            row["basket"] = receive.take()
            for job in jobs:
                job.result()
            rows.append(row)
    return rows


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-stockbell-{mode}.json"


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
